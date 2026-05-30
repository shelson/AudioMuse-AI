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
