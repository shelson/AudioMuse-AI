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
