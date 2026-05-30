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


def _ma_request(command, args=None, timeout=120):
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
            timeout=timeout,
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
    """Delete a playlist by ID. Returns True on success, False on failure."""
    result = _ma_request(_CMD["playlist_delete"], {"item_id": playlist_id})
    return bool(result)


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
                         {"item_id": track_id, "provider": "library"},
                         timeout=timeout)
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
