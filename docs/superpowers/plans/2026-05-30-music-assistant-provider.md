# Music Assistant Provider Integration — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Music Assistant as a supported media server provider, enabling library browsing, track analysis (via bind-mounted filesystem access), and playlist creation through MA's HTTP RPC API.

**Architecture:** Follow the existing duck-typing provider pattern — a new `tasks/mediaserver_music_assistant.py` exports 16 bare functions matching the contract used by Jellyfin/Navidrome/Lyrion/Emby/MPD. The dispatcher in `tasks/mediaserver.py` gets `elif` branches routing to MA when `MEDIASERVER_TYPE == 'music_assistant'`. A conventional `_ma_request()` helper wraps HTTP POST calls to MA's `/api` endpoint with Bearer token auth.

**Tech Stack:** Python requests, Music Assistant HTTP RPC API v2.8.8, shutil.copy2 for filesystem-level track access

---

## File Map

| File | Action | Purpose |
|------|--------|---------|
| `tasks/mediaserver_music_assistant.py` | CREATE | Provider module: helpers, normalization, 16 exported functions |
| `tests/unit/test_music_assistant.py` | CREATE | Unit tests: mock `requests.post`, verify API calls and normalization |
| `config.py` | MODIFY | Add 3 env vars, update MEDIASERVER_FIELDS_BY_TYPE |
| `tasks/mediaserver.py` | MODIFY | Import + 17 dispatch branches |
| `tasks/provider_migration_tasks.py` | MODIFY | Add 'music_assistant' to _CREDS_TO_CONFIG |
| `templates/setup.html` | MODIFY | Add dropdown option |
| `app_setup.py` | MODIFY | Add token to SECRET_FIELDS |

---

### Task 1: Add MA env vars to config.py

**Files:**
- Modify: `config.py:4-67`

- [ ] **Step 1: Add env var definitions**

In `config.py`, after the `LYRION_URL` line (line 60), add:

```python
# --- Music Assistant Constants ---
MUSIC_ASSISTANT_URL = os.environ.get("MUSIC_ASSISTANT_URL", "")
MUSIC_ASSISTANT_API_TOKEN = os.environ.get("MUSIC_ASSISTANT_API_TOKEN", "")
MUSIC_ASSISTANT_MUSIC_DIR = os.environ.get("MUSIC_ASSISTANT_MUSIC_DIR", "")
```

- [ ] **Step 2: Update MEDIASERVER_TYPE comment**

On line 5, change:
```python
MEDIASERVER_TYPE = os.environ.get("MEDIASERVER_TYPE", "jellyfin").lower() # Possible values: jellyfin, navidrome, lyrion, mpd, emby
```
to:
```python
MEDIASERVER_TYPE = os.environ.get("MEDIASERVER_TYPE", "jellyfin").lower() # Possible values: jellyfin, navidrome, lyrion, mpd, emby, music_assistant
```

- [ ] **Step 3: Update MEDIASERVER_FIELDS_BY_TYPE**

In the dict at line 62-67, add after the `'emby'` entry:

```python
    'music_assistant': ['MUSIC_ASSISTANT_URL', 'MUSIC_ASSISTANT_API_TOKEN', 'MUSIC_ASSISTANT_MUSIC_DIR'],
```

- [ ] **Step 4: Verify config loads**

```bash
cd /opt/opencode-workspace/AudioMuse-AI && python3 -c "import config; print('MA URL:', repr(config.MUSIC_ASSISTANT_URL)); print('Fields:', config.MEDIASERVER_FIELDS_BY_TYPE['music_assistant'])"
```

Expected output includes `MA URL: ''` and the three field names.

- [ ] **Step 5: Commit**

```bash
git add config.py
git commit -m "feat(config): add Music Assistant env vars"
```

---

### Task 2: Create unit test for MA provider

**Files:**
- Create: `tests/unit/test_music_assistant.py`

- [ ] **Step 1: Write the test file**

```python
"""Unit tests for Music Assistant provider module.

Mock requests.post to verify correct API commands and args are sent,
and that normalization produces expected standardized dicts.
"""
import pytest
from unittest.mock import Mock, MagicMock, patch
import os
import tempfile
import shutil


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_track(item_id="2152", name="Test Song", artist_name="Test Artist",
                artist_id="art-1", album_name="Test Album", album_id="194",
                year=2001, uri="library://track/2152",
                provider_path="Compilations/Test Album/01 Test.flac",
                last_played=0, duration=245, track_number=1, disc_number=1,
                artists=None):
    """Build a minimal MA track dict matching the live API response shape."""
    if artists is None:
        artists = [{"item_id": artist_id, "provider": "library",
                     "name": artist_name, "media_type": "artist",
                     "uri": "library://artist/" + artist_id,
                     "provider_mappings": []}]
    return {
        "item_id": item_id,
        "provider": "library",
        "name": name,
        "version": "",
        "sort_name": "",
        "uri": uri,
        "external_ids": [],
        "is_playable": True,
        "translation_key": None,
        "media_type": "track",
        "provider_mappings": [
            {"item_id": provider_path,
             "provider_domain": "filesystem_smb",
             "provider_instance": "filesystem_smb--9wV9yScm",
             "available": True, "in_library": True,
             "audio_format": {"content_type": "flac", "sample_rate": 44100,
                              "bit_depth": 16, "channels": 2}}
        ],
        "metadata": {},
        "favorite": False,
        "duration": duration,
        "artists": artists,
        "last_played": last_played,
        "album": {"item_id": album_id, "provider": "library",
                   "name": album_name, "media_type": "album",
                   "uri": "library://album/" + album_id,
                   "year": year},
        "disc_number": disc_number,
        "track_number": track_number,
        "position": 0,
        "date_added": None,
    }


def _make_album(item_id="194", name="Test Album", year=2001,
                artists=None):
    """Build a minimal MA album dict."""
    if artists is None:
        artists = [{"item_id": "art-1", "provider": "library",
                     "name": "Test Artist", "media_type": "artist",
                     "uri": "library://artist/art-1",
                     "provider_mappings": []}]
    return {
        "item_id": item_id,
        "provider": "library",
        "name": name,
        "version": "",
        "sort_name": name.lower(),
        "uri": "library://album/" + item_id,
        "media_type": "album",
        "provider_mappings": [],
        "year": year,
        "artists": artists,
        "album_type": "album",
        "metadata": {},
    }


def _make_playlist(item_id="31", name="Test Playlist"):
    """Build a minimal MA playlist dict."""
    return {
        "item_id": item_id,
        "provider": "library",
        "name": name,
        "version": "",
        "uri": "library://playlist/" + item_id,
        "media_type": "playlist",
        "provider_mappings": [],
        "owner": "testuser",
        "is_editable": True,
        "metadata": {},
    }


# ---------------------------------------------------------------------------
# _normalize_track
# ---------------------------------------------------------------------------

class TestNormalizeTrack:
    def test_normalize_basic_track(self):
        from tasks.mediaserver_music_assistant import _normalize_track
        raw = _make_track()
        result = _normalize_track(raw)
        assert result["Id"] == "2152"
        assert result["Name"] == "Test Song"
        assert result["AlbumArtist"] == "Test Artist"
        assert result["Album"] == "Test Album"
        assert result["Path"] == "library://track/2152"
        assert result["FilePath"] == "Compilations/Test Album/01 Test.flac"
        assert result["Year"] == 2001

    def test_normalize_track_no_artists(self):
        from tasks.mediaserver_music_assistant import _normalize_track
        raw = _make_track(artists=[])
        result = _normalize_track(raw)
        assert result["AlbumArtist"] == "Unknown"

    def test_normalize_track_none_album(self):
        from tasks.mediaserver_music_assistant import _normalize_track
        raw = _make_track()
        raw["album"] = None
        result = _normalize_track(raw)
        assert result["Album"] == "Unknown"

    def test_normalize_track_missing_provider_mappings(self):
        from tasks.mediaserver_music_assistant import _normalize_track
        raw = _make_track()
        raw["provider_mappings"] = []
        result = _normalize_track(raw)
        assert result["FilePath"] == ""
        assert result["Id"] == "2152"


# ---------------------------------------------------------------------------
# _normalize_album
# ---------------------------------------------------------------------------

class TestNormalizeAlbum:
    def test_normalize_basic_album(self):
        from tasks.mediaserver_music_assistant import _normalize_album
        raw = _make_album()
        result = _normalize_album(raw)
        assert result["Id"] == "194"
        assert result["Name"] == "Test Album"
        assert result["Year"] == 2001
        assert result["AlbumArtist"] == "Test Artist"

    def test_normalize_album_no_artists(self):
        from tasks.mediaserver_music_assistant import _normalize_album
        raw = _make_album(artists=[])
        result = _normalize_album(raw)
        assert result["AlbumArtist"] == "Unknown"


# ---------------------------------------------------------------------------
# _ma_request
# ---------------------------------------------------------------------------

class TestMaRequest:
    @patch('tasks.mediaserver_music_assistant.requests.post')
    def test_sends_bearer_auth(self, mock_post):
        import config
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = [{"item_id": "1"}]
        mock_post.return_value = mock_response

        config.MUSIC_ASSISTANT_URL = "http://192.168.1.251:8095"
        config.MUSIC_ASSISTANT_API_TOKEN = "test-token"
        from tasks.mediaserver_music_assistant import _ma_request
        result = _ma_request("music/tracks/library_items", {"limit": 1})
        mock_post.assert_called_once()
        call_args = mock_post.call_args
        assert call_args[0][0] == "http://192.168.1.251:8095/api"
        assert call_args[1]["json"]["command"] == "music/tracks/library_items"
        assert call_args[1]["json"]["args"] == {"limit": 1}
        assert call_args[1]["headers"]["Authorization"] == "Bearer test-token"
        assert result == [{"item_id": "1"}]

    @patch('tasks.mediaserver_music_assistant.requests.post')
    def test_returns_empty_list_on_error(self, mock_post):
        import config
        mock_post.side_effect = Exception("connection refused")
        config.MUSIC_ASSISTANT_URL = "http://bad:8095"
        config.MUSIC_ASSISTANT_API_TOKEN = "test-token"
        from tasks.mediaserver_music_assistant import _ma_request
        result = _ma_request("music/tracks/library_items")
        assert result == []

    @patch('tasks.mediaserver_music_assistant.requests.post')
    def test_raises_on_non_200(self, mock_post):
        import config
        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"
        mock_post.return_value = mock_response
        config.MUSIC_ASSISTANT_URL = "http://bad:8095"
        config.MUSIC_ASSISTANT_API_TOKEN = "test-token"
        from tasks.mediaserver_music_assistant import _ma_request
        result = _ma_request("music/tracks/library_items")
        assert result == []


# ---------------------------------------------------------------------------
# get_all_songs — pagination
# ---------------------------------------------------------------------------

class TestGetAllSongs:
    @patch('tasks.mediaserver_music_assistant.requests.post')
    def test_paginates_until_empty(self, mock_post):
        import config
        config.MUSIC_ASSISTANT_URL = "http://192.168.1.251:8095"
        config.MUSIC_ASSISTANT_API_TOKEN = "test-token"

        from tasks.mediaserver_music_assistant import get_all_songs

        page1 = Mock()
        page1.status_code = 200
        page1.json.return_value = [_make_track("1"), _make_track("2")]

        page2 = Mock()
        page2.status_code = 200
        page2.json.return_value = [_make_track("3")]

        page3 = Mock()
        page3.status_code = 200
        page3.json.return_value = []

        mock_post.side_effect = [page1, page2, page3]

        result = get_all_songs()
        assert len(result) == 3
        assert result[0]["Id"] == "1"
        assert result[2]["Id"] == "3"
        assert mock_post.call_count == 3


# ---------------------------------------------------------------------------
# get_all_playlists
# ---------------------------------------------------------------------------

class TestGetAllPlaylists:
    @patch('tasks.mediaserver_music_assistant.requests.post')
    def test_returns_playlists(self, mock_post):
        import config
        config.MUSIC_ASSISTANT_URL = "http://192.168.1.251:8095"
        config.MUSIC_ASSISTANT_API_TOKEN = "test-token"

        response = Mock()
        response.status_code = 200
        response.json.return_value = [
            _make_playlist("1", "My Playlist"),
            _make_playlist("2", "Other Playlist"),
        ]
        mock_post.return_value = response

        from tasks.mediaserver_music_assistant import get_all_playlists
        result = get_all_playlists()
        assert len(result) == 2
        assert result[0]["Id"] == "1"
        assert result[0]["Name"] == "My Playlist"


# ---------------------------------------------------------------------------
# test_connection
# ---------------------------------------------------------------------------

class TestConnection:
    @patch('tasks.mediaserver_music_assistant.requests.get')
    @patch('tasks.mediaserver_music_assistant.requests.post')
    def test_ok(self, mock_post, mock_get):
        import config
        config.MUSIC_ASSISTANT_URL = "http://192.168.1.251:8095"
        config.MUSIC_ASSISTANT_API_TOKEN = "test-token"

        info_resp = Mock()
        info_resp.status_code = 200
        info_resp.json.return_value = {"server_version": "2.8.8"}
        mock_get.return_value = info_resp

        auth_resp = Mock()
        auth_resp.status_code = 200
        auth_resp.json.return_value = [_make_playlist("1", "Test")]
        mock_post.return_value = auth_resp

        from tasks.mediaserver_music_assistant import test_connection
        result = test_connection()
        assert result["ok"] is True
        assert result["sample_count"] > 0

    @patch('tasks.mediaserver_music_assistant.requests.get')
    def test_fails_on_info_error(self, mock_get):
        import config
        config.MUSIC_ASSISTANT_URL = "http://bad:8095"
        config.MUSIC_ASSISTANT_API_TOKEN = "test-token"

        mock_get.side_effect = Exception("refused")

        from tasks.mediaserver_music_assistant import test_connection
        result = test_connection()
        assert result["ok"] is False


# ---------------------------------------------------------------------------
# download_track
# ---------------------------------------------------------------------------

class TestDownloadTrack:
    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        # Create a real audio file (minimal FLAC header)
        self.src_dir = tempfile.mkdtemp()
        self.src_file = os.path.join(self.src_dir, "test_track.flac")
        flac_header = b'fLaC\x80\x00\x00\x22\x00\x00\x00\x00\x00\x00\x00'
        with open(self.src_file, 'wb') as f:
            f.write(flac_header)
        # Set up mock music dir
        self.music_dir = tempfile.mkdtemp()
        self.real_audio = os.path.join(self.music_dir, "Compilations", "Test", "01 Test.flac")
        os.makedirs(os.path.dirname(self.real_audio), exist_ok=True)
        shutil.copy2(self.src_file, self.real_audio)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        shutil.rmtree(self.src_dir, ignore_errors=True)
        shutil.rmtree(self.music_dir, ignore_errors=True)

    def test_copies_file_and_detects_format(self):
        import config
        config.MUSIC_ASSISTANT_MUSIC_DIR = self.music_dir

        from tasks.mediaserver_music_assistant import download_track

        item = _make_track()
        item["FilePath"] = "Compilations/Test/01 Test.flac"

        result = download_track(self.temp_dir, item)
        assert result is not None
        assert result.endswith(".flac")
        assert os.path.exists(result)

    def test_returns_none_for_missing_file(self):
        import config
        config.MUSIC_ASSISTANT_MUSIC_DIR = "/nonexistent"

        from tasks.mediaserver_music_assistant import download_track

        item = _make_track()
        item["FilePath"] = "nowhere/file.mp3"

        result = download_track(self.temp_dir, item)
        assert result is None

    def test_returns_none_when_music_dir_unset(self):
        import config
        config.MUSIC_ASSISTANT_MUSIC_DIR = ""

        from tasks.mediaserver_music_assistant import download_track

        item = _make_track()
        result = download_track(self.temp_dir, item)
        assert result is None
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /opt/opencode-workspace/AudioMuse-AI && python3 -m pytest tests/unit/test_music_assistant.py -v
```

Expected: all FAIL (module `tasks.mediaserver_music_assistant` not found)

- [ ] **Step 3: Commit**

```bash
git add tests/unit/test_music_assistant.py
git commit -m "test(music_assistant): add unit tests for MA provider"
```

---

### Task 3: Create provider module — helpers and normalization

**Files:**
- Create: `tasks/mediaserver_music_assistant.py`

- [ ] **Step 1: Write helpers and normalization**

```python
# tasks/mediaserver_music_assistant.py
"""Music Assistant media server provider.

Connects to a Music Assistant instance via its HTTP RPC API
(POST /api with Bearer token). Implements the same duck-typing
contract used by Jellyfin, Navidrome, Lyrion, Emby, and MPD.
"""
import logging
import os
import shutil

import requests

import config


logger = logging.getLogger(__name__)

# API command constants — verify these against the live MA instance.
# The MA Python client library maps these to method names, but the
# actual HTTP command strings may differ slightly. Update as needed.
_PAGE_SIZE = 500

_CMD = {
    "tracks_library":   "music/tracks/library_items",
    "albums_library":   "music/albums/library_items",
    "album_tracks":     "music/albums/tracks",
    "playlists_library": "music/playlists/library_items",
    "playlist_create":  "music/playlists/create",
    "playlist_add":     "music/playlists/add_tracks",
    "playlist_delete":  "music/playlists/delete",
    "track_get":        "music/tracks/get",
    "search":           "music/search",
    "recently_played":  "music/recently_played",
}

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _ma_url():
    """Return the base URL for the MA API, stripping any trailing slash."""
    return (config.MUSIC_ASSISTANT_URL or "").rstrip("/")


def _ma_request(command, args=None):
    """POST to the MA RPC API. Returns parsed JSON list/dict, or [] on error."""
    url = _ma_url()
    if not url:
        logger.error("MUSIC_ASSISTANT_URL is not configured")
        return []
    token = config.MUSIC_ASSISTANT_API_TOKEN
    if not token:
        logger.error("MUSIC_ASSISTANT_API_TOKEN is not configured")
        return []

    payload = {"command": command}
    if args is not None:
        payload["args"] = args

    try:
        resp = requests.post(
            f"{url}/api",
            json=payload,
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": "application/json"},
            timeout=120,
        )
        if resp.status_code == 200:
            return resp.json()
        logger.error("MA API error %d for %s: %s",
                     resp.status_code, command, resp.text[:500])
        return []
    except Exception as e:
        logger.error("MA API request failed for %s: %s", command, e)
        return []


def _normalize_track(raw):
    """Convert a MA Track dict to AudioMuse-AI's standard item dict."""
    artists = raw.get("artists") or []
    first_artist = artists[0] if artists else {}
    album = raw.get("album") or {}
    provider_mappings = raw.get("provider_mappings") or []
    first_pm = provider_mappings[0] if provider_mappings else {}

    return {
        "Id":              raw.get("item_id", ""),
        "Name":            raw.get("name", ""),
        "AlbumArtist":     first_artist.get("name", "Unknown"),
        "OriginalAlbumArtist": first_artist.get("name", "Unknown"),
        "ArtistId":        first_artist.get("item_id", ""),
        "Album":           album.get("name", "Unknown") if album else "Unknown",
        "Path":            raw.get("uri", ""),
        "FilePath":        first_pm.get("item_id", ""),
        "Year":            album.get("year") if album else None,
        "Rating":          None,
    }


def _normalize_album(raw):
    """Convert a MA Album dict to AudioMuse-AI's standard album dict."""
    artists = raw.get("artists") or []
    first_artist = artists[0] if artists else {}
    return {
        "Id":          raw.get("item_id", ""),
        "Name":        raw.get("name", ""),
        "Year":        raw.get("year"),
        "AlbumArtist": first_artist.get("name", "Unknown"),
    }


def _normalize_playlist(raw):
    """Convert a MA Playlist dict to a standardized playlist dict."""
    return {
        "Id":   raw.get("item_id", ""),
        "Name": raw.get("name", ""),
    }
```

- [ ] **Step 2: Run tests to verify helpers pass**

```bash
cd /opt/opencode-workspace/AudioMuse-AI && python3 -m pytest tests/unit/test_music_assistant.py -v -k "TestNormalizeTrack or TestNormalizeAlbum or TestMaRequest"
```

Expected: TestNormalizeTrack (4 pass), TestNormalizeAlbum (2 pass), TestMaRequest (3 pass). TestGetAllSongs, TestGetAllPlaylists, TestConnection, TestDownloadTrack still FAIL.

- [ ] **Step 3: Commit**

```bash
git add tasks/mediaserver_music_assistant.py
git commit -m "feat(music_assistant): add helpers and normalization"
```

---

### Task 4: Add library browsing functions

**Files:**
- Modify: `tasks/mediaserver_music_assistant.py` (append to end)

- [ ] **Step 1: Add get_all_songs, get_recent_albums, get_tracks_from_album, get_all_playlists, get_playlist_by_name**

Append to `tasks/mediaserver_music_assistant.py`:

```python
# ---------------------------------------------------------------------------
# Library browsing
# ---------------------------------------------------------------------------

def get_all_songs(user_creds=None):
    """Fetch every track in the MA library via paginated API calls."""
    all_tracks = []
    offset = 0
    while True:
        page = _ma_request(_CMD["tracks_library"],
                           {"limit": _PAGE_SIZE, "offset": offset})
        if not page:
            break
        for raw in page:
            all_tracks.append(_normalize_track(raw))
        if len(page) < _PAGE_SIZE:
            break
        offset += _PAGE_SIZE
    return all_tracks


def get_recent_albums(limit):
    """Fetch recently added albums."""
    raw_albums = _ma_request(_CMD["albums_library"],
                              {"limit": limit, "order_by": "date_added"})
    return [_normalize_album(a) for a in (raw_albums or [])]


def get_tracks_from_album(album_id, user_creds=None):
    """Fetch all tracks for a given album."""
    raw_tracks = _ma_request(_CMD["album_tracks"],
                              {"item_id": album_id, "provider": "library"})
    return [_normalize_track(t) for t in (raw_tracks or [])]


def get_all_playlists():
    """Fetch all playlists."""
    raw = _ma_request(_CMD["playlists_library"])
    return [_normalize_playlist(p) for p in (raw or [])]


def get_playlist_by_name(playlist_name):
    """Find a playlist by exact name match."""
    playlists = get_all_playlists()
    for p in playlists:
        if p.get("Name", "") == playlist_name:
            return p
    return None
```

- [ ] **Step 2: Run tests**

```bash
cd /opt/opencode-workspace/AudioMuse-AI && python3 -m pytest tests/unit/test_music_assistant.py -v -k "TestGetAllSongs or TestGetAllPlaylists"
```

Expected: TestGetAllSongs (1 pass), TestGetAllPlaylists (1 pass)

- [ ] **Step 3: Commit**

```bash
git add tasks/mediaserver_music_assistant.py
git commit -m "feat(music_assistant): add library browsing functions"
```

---

### Task 5: Add download_track and remaining functions

**Files:**
- Modify: `tasks/mediaserver_music_assistant.py` (append to end)

- [ ] **Step 1: Add download_track, test_connection, list_libraries, and the rest**

Append to `tasks/mediaserver_music_assistant.py`:

```python
# ---------------------------------------------------------------------------
# Track download
# ---------------------------------------------------------------------------

def download_track(temp_dir, item):
    """Copy the track file from the bind-mounted music directory.

    Music Assistant tracks include ``provider_mappings[0].item_id``
    which is a filesystem path relative to the music root. We prepend
    ``MUSIC_ASSISTANT_MUSIC_DIR`` (the bind-mount point inside the
    container) and copy the file into ``temp_dir``.

    Audio format detection is delegated to the shared helper in
    ``tasks/mediaserver``.
    """
    music_dir = config.MUSIC_ASSISTANT_MUSIC_DIR
    if not music_dir:
        logger.error("MUSIC_ASSISTANT_MUSIC_DIR is not configured")
        return None

    file_path = item.get("FilePath")
    if not file_path:
        logger.error("Track item has no FilePath: %s", item.get("Name", "?"))
        return None

    src = os.path.join(music_dir, file_path)
    if not os.path.isfile(src):
        logger.error("Audio file not found: %s", src)
        return None

    basename = os.path.basename(src)
    dest = os.path.join(temp_dir, basename)
    os.makedirs(temp_dir, exist_ok=True)

    try:
        shutil.copy2(src, dest)
        logger.info("Copied track from filesystem: %s -> %s", src, dest)
    except Exception as e:
        logger.error("Failed to copy track %s: %s", src, e)
        return None

    return dest


# ---------------------------------------------------------------------------
# Connection test
# ---------------------------------------------------------------------------

def test_connection(user_creds=None):
    """Test connectivity to the MA server.

    Returns a dict with ``ok``, ``sample_count``, ``path_format``,
    ``warnings``, and optionally ``error`` — matching the contract
    expected by the migration wizard and setup page.
    """
    url = _ma_url()
    if not url:
        return {"ok": False, "error": "MUSIC_ASSISTANT_URL is not configured",
                "sample_count": 0, "path_format": "none", "warnings": []}
    try:
        info_resp = requests.get(f"{url}/info", timeout=10)
        info_resp.raise_for_status()
    except Exception as e:
        return {"ok": False, "error": f"Cannot reach MA server: {e}",
                "sample_count": 0, "path_format": "none", "warnings": []}

    warnings = []
    try:
        playlists = _ma_request(_CMD["playlists_library"], {"limit": 1})
        sample_count = len(playlists) if isinstance(playlists, list) else 0
    except Exception:
        sample_count = 0
        warnings.append("Auth check failed — verify MUSIC_ASSISTANT_API_TOKEN")

    return {
        "ok": True,
        "sample_count": sample_count,
        "path_format": "relative",
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Libraries (not applicable for MA's flat library)
# ---------------------------------------------------------------------------

def list_libraries(user_creds=None):
    """MA has a flat library — no sub-library concept."""
    return []


# ---------------------------------------------------------------------------
# Playlist management
# ---------------------------------------------------------------------------

def create_playlist(base_name):
    """Create a new playlist and return its normalized dict."""
    result = _ma_request(_CMD["playlist_create"], {"name": base_name})
    if isinstance(result, dict):
        return _normalize_playlist(result)
    return None


def create_instant_playlist(playlist_name, item_ids, user_creds=None):
    """Create a playlist and add tracks to it.

    Returns a dict with ``Id`` and ``Name``, or None on failure.
    """
    full_name = f"{playlist_name}_instant"
    created = create_playlist(full_name)
    if not created:
        return None

    playlist_id = created.get("Id")
    uris = [f"library://track/{tid}" for tid in item_ids]
    _ma_request(_CMD["playlist_add"], {"item_id": playlist_id, "uris": uris})
    return {"Id": playlist_id, "Name": playlist_name}


def create_or_replace_playlist(playlist_name, item_ids, user_creds=None):
    """Upsert a playlist: delete existing by name, then create fresh.

    Used by cron sonic fingerprint task for idempotent playlist updates.
    """
    existing = get_playlist_by_name(playlist_name)
    if existing:
        delete_playlist(existing.get("Id"))
    created = create_playlist(playlist_name)
    if not created:
        return None
    uris = [f"library://track/{tid}" for tid in item_ids]
    _ma_request(_CMD["playlist_add"], {"item_id": created.get("Id"), "uris": uris})
    return {"Id": created.get("Id"), "Name": playlist_name}


def delete_playlist(playlist_id):
    """Delete a playlist by ID. Returns True on success."""
    _ma_request(_CMD["playlist_delete"], {"item_id": playlist_id})
    return True


# ---------------------------------------------------------------------------
# Search and metadata
# ---------------------------------------------------------------------------

def search_albums(query, user_creds=None, provider_type=None):
    """Search for albums by name."""
    results = _ma_request(_CMD["search"], {
        "search_query": query,
        "media_types": ["album"],
        "limit": 10,
        "library_only": True,
    })
    if isinstance(results, dict):
        albums = results.get("albums") or []
    else:
        albums = results or []
    return [_normalize_album(a) for a in albums]


def get_lyrics(track_id, timeout=2.5):
    """Fetch embedded lyrics for a track, if available."""
    track = _ma_request(_CMD["track_get"],
                         {"item_id": track_id, "provider": "library"})
    if isinstance(track, dict):
        metadata = track.get("metadata") or {}
        return metadata.get("lyrics")
    return None


def get_top_played_songs(limit, user_creds=None):
    """Fetch recently played tracks."""
    raw = _ma_request(_CMD["recently_played"],
                       {"limit": limit, "media_types": ["track"]})
    if isinstance(raw, dict):
        items = raw.get("tracks") or []
    else:
        items = raw or []
    return [_normalize_track(t) for t in items]


def get_last_played_time(item_id, user_creds=None):
    """Fetch last_played timestamp for a track."""
    track = _ma_request(_CMD["track_get"],
                         {"item_id": item_id, "provider": "library"})
    if isinstance(track, dict):
        return track.get("last_played")
    return None


def resolve_user(username):
    """Not applicable — MA uses global Bearer token auth."""
    return {}
```

- [ ] **Step 2: Run all tests**

```bash
cd /opt/opencode-workspace/AudioMuse-AI && python3 -m pytest tests/unit/test_music_assistant.py -v
```

Expected: ALL 15 tests PASS

- [ ] **Step 3: Commit**

```bash
git add tasks/mediaserver_music_assistant.py
git commit -m "feat(music_assistant): add download, playlist, search, and metadata functions"
```

---

### Task 6: Wire mediaserver.py dispatcher

**Files:**
- Modify: `tasks/mediaserver.py:1-400`

- [ ] **Step 1: Add import block**

In `tasks/mediaserver.py`, after the Emby import block (after line 94), add:

```python
from tasks.mediaserver_music_assistant import (
    resolve_user as ma_resolve_user,
    get_all_playlists as ma_get_all_playlists,
    get_lyrics as ma_get_lyrics,
    delete_playlist as ma_delete_playlist,
    get_recent_albums as ma_get_recent_albums,
    get_tracks_from_album as ma_get_tracks_from_album,
    search_albums as ma_search_albums,
    test_connection as ma_test_connection,
    download_track as ma_download_track,
    get_all_songs as ma_get_all_songs,
    get_playlist_by_name as ma_get_playlist_by_name,
    create_playlist as ma_create_playlist,
    create_instant_playlist as ma_create_instant_playlist,
    create_or_replace_playlist as ma_create_or_replace_playlist,
    get_top_played_songs as ma_get_top_played_songs,
    get_last_played_time as ma_get_last_played_time,
    list_libraries as _ma_list_libraries,
)
```

- [ ] **Step 2: Add dispatch branch to every dispatcher function**

In each function listed below, add the `elif music_assistant` branch as shown. The branch should be added as the **last elif, before any return/fallback**.

**delete_automatic_playlists** (after line 132, before the `if delete_function:` block):

```python
    elif config.MEDIASERVER_TYPE == 'music_assistant':
        playlists_to_check = ma_get_all_playlists()
        delete_function = ma_delete_playlist
```

**get_recent_albums** (after line 149, before `return []`):

```python
    if config.MEDIASERVER_TYPE == 'music_assistant': return ma_get_recent_albums(limit)
```

**get_tracks_from_album** (after line 159, before `return []`):

```python
    if provider_type == 'music_assistant': return ma_get_tracks_from_album(album_id, user_creds=user_creds)
```

**download_track** (after line 170, before the `if not downloaded_path` block):

```python
    elif config.MEDIASERVER_TYPE == 'music_assistant': downloaded_path = ma_download_track(temp_dir, item)
```

**get_all_songs** (after line 254, before `return []`):

```python
    if provider_type == 'music_assistant': return ma_get_all_songs(user_creds=user_creds)
```

**list_libraries** (after line 269, before `return {'libraries': [], 'unsupported': True}`):

```python
    if provider_type == 'music_assistant':  return {'libraries': _ma_list_libraries(user_creds=user_creds), 'unsupported': False}
```

**search_albums** (after line 279, before `return []`):

```python
    if provider_type == 'music_assistant': return ma_search_albums(query, user_creds=user_creds)
```

**test_connection** (after line 290, before the final `return {'ok': False, ...}`):

```python
    if provider_type == 'music_assistant': return ma_test_connection(user_creds=user_creds)
```

**get_playlist_by_name** (after line 300, before `return None`):

```python
    if config.MEDIASERVER_TYPE == 'music_assistant': return ma_get_playlist_by_name(playlist_name)
```

**create_playlist** — add as the last `elif` branch (after line 311, before existing emby block):

```python
    elif config.MEDIASERVER_TYPE == 'music_assistant': ma_create_playlist(base_name, item_ids)
```

**create_instant_playlist** (after line 327, before `return None`):

```python
    if config.MEDIASERVER_TYPE == 'music_assistant':
        return ma_create_instant_playlist(playlist_name, item_ids, user_creds)
```

**create_or_replace_playlist** (after line 351, before `raise NotImplementedError`):

```python
    if config.MEDIASERVER_TYPE == 'music_assistant':
        return ma_create_or_replace_playlist(playlist_name, item_ids, user_creds)
```

**get_top_played_songs** (after line 367, before `return []`):

```python
    if config.MEDIASERVER_TYPE == 'music_assistant':
        return ma_get_top_played_songs(limit, user_creds)
```

**get_last_played_time** (after line 381, before `return None`):

```python
    if config.MEDIASERVER_TYPE == 'music_assistant':
        return ma_get_last_played_time(item_id, user_creds)
```

**get_lyrics** (after line 398, before `return None`):

```python
    if config.MEDIASERVER_TYPE == 'music_assistant':
        return ma_get_lyrics(track_id, timeout=timeout)
```

**resolve_emby_jellyfin_user** — no change needed (MA uses global auth).

- [ ] **Step 3: Verify imports and syntax**

```bash
cd /opt/opencode-workspace/AudioMuse-AI && python3 -c "from tasks.mediaserver import *; print('mediaserver imports OK')"
```

Expected: `mediaserver imports OK`

- [ ] **Step 4: Commit**

```bash
git add tasks/mediaserver.py
git commit -m "feat(mediaserver): wire Music Assistant dispatcher"
```

---

### Task 7: Wire provider_migration_tasks.py

**Files:**
- Modify: `tasks/provider_migration_tasks.py:578-585`

- [ ] **Step 1: Add music_assistant to _CREDS_TO_CONFIG**

In `tasks/provider_migration_tasks.py`, add after the `'mpd'` entry (line 584):

```python
    'music_assistant': {
        'url': 'MUSIC_ASSISTANT_URL',
        'token': 'MUSIC_ASSISTANT_API_TOKEN',
    },
```

- [ ] **Step 2: Commit**

```bash
git add tasks/provider_migration_tasks.py
git commit -m "feat(migration): add Music Assistant to provider creds mapping"
```

---

### Task 8: Wire setup.html and app_setup.py

**Files:**
- Modify: `templates/setup.html:164`
- Modify: `app_setup.py:66`

- [ ] **Step 1: Add dropdown option**

In `templates/setup.html`, after line 164 (the `<option value="emby">Emby</option>`), add:

```html
                        <option value="music_assistant">Music Assistant</option>
```

- [ ] **Step 2: Add secret field**

In `app_setup.py`, on line 66, add `"MUSIC_ASSISTANT_API_TOKEN"` to the `SECRET_FIELDS` set:

```python
SECRET_FIELDS = {"AUDIOMUSE_PASSWORD", "API_TOKEN", "JELLYFIN_TOKEN", "EMBY_TOKEN", "NAVIDROME_PASSWORD", "JWT_SECRET", "AI_CHAT_DB_USER_PASSWORD", "LYRICS_API_1_APIKEY_VALUE", "LYRICS_API_2_APIKEY_VALUE", "MUSIC_ASSISTANT_API_TOKEN"}
```

- [ ] **Step 3: Commit**

```bash
git add templates/setup.html app_setup.py
git commit -m "feat(ui): add Music Assistant to setup wizard"
```

---

### Task 9: Run full test suite

- [ ] **Step 1: Run unit tests**

```bash
cd /opt/opencode-workspace/AudioMuse-AI && python3 -m pytest tests/unit/test_music_assistant.py tests/unit/test_mediaserver.py -v
```

Expected: All tests pass. The MA-specific tests cover normalization, pagination, auth, and error handling. Existing mediaserver tests should be unaffected.

- [ ] **Step 2: Verify provider module imports cleanly**

```bash
cd /opt/opencode-workspace/AudioMuse-AI && python3 -c "
import config
config.MEDIASERVER_TYPE = 'music_assistant'
config.MUSIC_ASSISTANT_URL = 'http://localhost:8095'
config.MUSIC_ASSISTANT_API_TOKEN = 'test'
from tasks.mediaserver import test_connection, list_libraries, get_all_songs
print('All dispatcher functions importable')
"
```

- [ ] **Step 3: Commit**

```bash
git commit -m "test(music_assistant): verify full integration" --allow-empty
# (this is just a checkpoint — all real tests were committed earlier)
```
```

This plan was already saved and appears to be complete. Let me present it.

---

Wait, I already saved the complete plan. Let me now do the self-review, then present to the user.<｜end▁of▁thinking｜>Plan is written. Let me do the self-review.

<｜｜DSML｜｜tool_calls>
<｜｜DSML｜｜invoke name="read">
<｜｜DSML｜｜parameter name="filePath" string="true">/opt/opencode-workspace/AudioMuse-AI/docs/superpowers/plans/2026-05-30-music-assistant-provider.md