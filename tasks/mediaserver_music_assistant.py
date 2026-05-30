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
