# Music Assistant Provider Integration — Design Spec

**Date:** 2026-05-30
**Status:** Draft

---

## Overview

Add Music Assistant (MA) as a supported media server provider in AudioMuse-AI. This enables library browsing, track analysis, and playlist creation through the Music Assistant RPC API, as well as provider migration (preserving existing embeddings by remapping item_ids from Lyrion → MA).

## Motivation

The user is switching from Lyrion (Logitech Media Server) to Music Assistant as their music backend. AudioMuse needs to:
1. Create playlists on MA from the UI (instant playlists, sonic fingerprints)
2. Walk the MA library for analysis (fresh or via migration)
3. Preserve existing analysis data via the provider migration system

Music Assistant runs on the local network (192.168.1.251:8095) with a Bearer-token-authenticated RPC API. The audiomuse Docker containers run on the same NAS that hosts the music files, enabling direct filesystem access for track analysis.

## Design

### New File: `tasks/mediaserver_music_assistant.py`

A new provider module following the existing duck-typing pattern (no base class — 13 exported functions matching the contract used by other providers).

#### Shared Helpers

- `_ma_request(command, args=None)` — HTTP POST to `{MUSIC_ASSISTANT_URL}/api` with `Authorization: Bearer {MUSIC_ASSISTANT_API_TOKEN}`, JSON body `{"command": command, "args": args}`. Returns parsed JSON. Raises on non-200.
- `_ma_url(path)` — returns `f"{config.MUSIC_ASSISTANT_URL}{path}"`
- `_normalize_track(raw)` — converts MA Track dict to AudioMuse standard item dict
- `_normalize_album(raw)` — converts MA Album dict to AudioMuse standard album dict
- `_normalize_playlist(raw)` — converts MA Playlist dict to standardized playlist dict

#### Track Normalization (MA → AudioMuse)

| AudioMuse Key    | Source                        | Notes                                |
|------------------|-------------------------------|--------------------------------------|
| Id               | `raw.item_id`                 | String ID                            |
| Name             | `raw.name`                    | Track title                          |
| AlbumArtist      | `raw.artists[0].name`         | First artist in artists list         |
| OriginalAlbumArtist | `raw.artists[0].name`      | Same as AlbumArtist                  |
| ArtistId         | `raw.artists[0].item_id`      | MA artist ID                         |
| Album            | `raw.album.name`              | From embedded album object           |
| Path             | `raw.uri`                     | e.g., `library://track/2152`         |
| FilePath         | `raw.provider_mappings[0].item_id` | Filesystem relative path         |
| Year             | `raw.album.year`              | May be None                          |
| Rating           | None                          | MA doesn't expose ratings            |

#### Album Normalization (MA → AudioMuse)

| AudioMuse Key | Source         |
|---------------|----------------|
| Id            | `raw.item_id`  |
| Name          | `raw.name`     |
| Year          | `raw.year`     |
| AlbumArtist   | `raw.artists[0].name` |

#### Exported Functions

All functions must be importable as bare names (no class wrapping). Error handling: wrap all MA API calls in try/except, log errors, return sensible defaults (empty list, None, False).

| Function | Implementation | Notes |
|----------|---------------|-------|
| `get_recent_albums(limit)` | `music/albums/library_items` with `{"limit": limit, "order_by": "date_added"}` | Normalize each album |
| `get_tracks_from_album(album_id, user_creds=None)` | `music/albums/tracks` with `{"item_id": album_id, "provider": "library"}` | user_creds ignored (MA uses global auth) |
| `download_track(temp_dir, item)` | Read `item["FilePath"]`, prepend `MUSIC_ASSISTANT_MUSIC_DIR`, copy to `temp_dir/{filename}`, detect audio format from magic bytes using existing `_detect_audio_format()` | Uses direct filesystem access |
| `get_all_songs(user_creds=None)` | Paginated `music/tracks/library_items` with `{"limit": 500, "offset": N}` | Iterate until empty page returned |
| `get_all_playlists()` | `music/playlists/library_items` | Normalize each |
| `get_playlist_by_name(name)` | Call `get_all_playlists()`, filter by exact name match | Returns dict or None |
| `create_playlist(base_name)` | `music/playlists/create` with `{"name": base_name}` | Returns normalized dict |
| `create_instant_playlist(name, item_ids, user_creds=None)` | Call `create_playlist("{name}_instant")`, then `music/playlists/add_tracks` with `{"item_id": playlist_id, "uris": [f"library://track/{id}" for id in item_ids]}`. Returns `{"Id": playlist_id, "Name": name}` | Batching TBD based on API limits |
| `create_or_replace_playlist(name, item_ids, user_creds=None)` | Check if playlist exists via `get_playlist_by_name()`, delete if found via `music/playlists/delete`, then create fresh | For cron sonic fingerprint upserts |
| `delete_playlist(playlist_id)` | `music/playlists/delete` with `{"item_id": playlist_id}` | Returns bool |
| `test_connection()` | GET `/info` (no auth) + authenticated `music/playlists/library_items` with limit=1 | Returns `{"ok": True/False, "error": "..."}` |
| `list_libraries()` | Return empty list `[]` | MA has flat library structure |
| `search_albums(query, limit=10)` | `music/search` with `{"search_query": query, "media_types": ["album"], "limit": limit, "library_only": True}` | Returns normalized album list |
| `get_lyrics(track_id)` | `music/tracks/get` with `{"item_id": track_id, "provider": "library"}` → `track.metadata.lyrics` | Returns string or None |
| `get_top_played_songs(limit, user_creds=None)` | `music/recently_played` with `{"limit": limit, "media_types": ["track"]}` | Normalize each track |
| `get_last_played_time(item_id, user_creds=None)` | `music/tracks/get` with `{"item_id": item_id, "provider": "library"}` → `track.last_played` | Returns int timestamp or None |
| `resolve_user(username)` | Not applicable — return `{}` stub | MA global auth |

### Changes to Existing Files

#### `config.py`

```python
MUSIC_ASSISTANT_URL = os.environ.get("MUSIC_ASSISTANT_URL", "")
MUSIC_ASSISTANT_API_TOKEN = os.environ.get("MUSIC_ASSISTANT_API_TOKEN", "")
MUSIC_ASSISTANT_MUSIC_DIR = os.environ.get("MUSIC_ASSISTANT_MUSIC_DIR", "")

MEDIASERVER_TYPE = os.environ.get("MEDIASERVER_TYPE", "jellyfin").lower()
# Possible values: jellyfin, navidrome, lyrion, mpd, emby, music_assistant

MEDIASERVER_FIELDS_BY_TYPE = {
    # ... existing entries ...
    'music_assistant': ['MUSIC_ASSISTANT_URL', 'MUSIC_ASSISTANT_API_TOKEN', 'MUSIC_ASSISTANT_MUSIC_DIR'],
}
```

#### `tasks/mediaserver.py`

1. Add import block for `tasks.mediaserver_music_assistant` (aliasing all 13 functions as `ma_*`)
2. Add `elif config.MEDIASERVER_TYPE == 'music_assistant':` branch to every dispatcher function:
   - `get_recent_albums`, `get_tracks_from_album`, `download_track`
   - `get_all_songs`, `get_all_playlists`, `get_playlist_by_name`
   - `create_playlist`, `create_instant_playlist`, `create_or_replace_playlist`, `delete_playlist`
   - `delete_automatic_playlists` (uses delete_playlist + get_all_playlists internally)
   - `test_connection`, `list_libraries`, `search_albums`
   - `get_lyrics`, `get_top_played_songs`, `get_last_played_time`
   - `resolve_user`

#### `tasks/provider_migration_tasks.py`

Add to `_CREDS_TO_CONFIG` dict (line 578):
```python
'music_assistant': {
    'url': 'MUSIC_ASSISTANT_URL',
    'token': 'MUSIC_ASSISTANT_API_TOKEN',
    'music_dir': 'MUSIC_ASSISTANT_MUSIC_DIR',
},
```

#### `templates/setup.html`

Add `<option value="music_assistant">Music Assistant</option>` to the MEDIASERVER_TYPE `<select>` dropdown.

#### `app_setup.py`

Add `'MUSIC_ASSISTANT_API_TOKEN'` to the `SECRET_FIELDS` set (line ~66).

### API Command Mapping (implementation reference)

The Python client library method names may not exactly match the HTTP command strings. During implementation, verify each command against the live API. The mapping should be stored as constants at the top of `mediaserver_music_assistant.py` for easy correction:

```python
_CMD = {
    'tracks_library': 'music/tracks/library_items',
    'albums_library': 'music/albums/library_items',
    'album_tracks': 'music/albums/tracks',
    'playlists_library': 'music/playlists/library_items',
    'playlist_create': 'music/playlists/create',
    'playlist_add': 'music/playlists/add_tracks',
    'playlist_delete': 'music/playlists/delete',
    'track_get': 'music/tracks/get',
    'search': 'music/search',
    'recently_played': 'music/recently_played',
}
```

## Edge Cases

- **Pagination**: `get_all_songs()` must iterate all pages (500/size). Stop when an empty or shorter-than-limit page is returned.
- **Artist extraction**: Use `artists[0]` as "best" artist. Handle empty artists list gracefully (fallback to "Unknown").
- **Filesystem paths**: `download_track()` must handle missing files gracefully — `MUSIC_ASSISTANT_MUSIC_DIR` may be unset or path may not exist. Return `None` on failure so the analysis pipeline can skip.
- **Empty library**: All get_* functions return empty lists when MA has no matching items.
- **API errors**: All `_ma_request()` calls wrapped in try/except. Log full error, return sensible default.
- **No sub-libraries**: `list_libraries()` returns `[]`. MA treats the entire library as a flat collection.

## Token Usage Estimate

Since the MA API uses Bearer token auth (already configured in `.env`), no new tokens or secrets are needed. The `MUSIC_ASSISTANT_MUSIC_DIR` is a bind-mount path, not a secret.

## Migration Path

Existing users on Lyrion can use the provider migration wizard (`app_provider_migration.py` + `provider_migration_tasks.py`) to:
1. Probe the MA library (walks all tracks via `get_all_songs()`)
2. Match tracks by title/artist against the old Lyrion data
3. Rewrite all `item_id` references in Postgres (embeddings, Voyager indexes, etc.)
4. Persist `MEDIASERVER_TYPE=music_assistant` credentials

This preserves all analysis embeddings. Fresh analysis through MA is also supported via the cron pipeline.

## Verification

- Unit test: `tests/unit/test_music_assistant.py` — mock `_ma_request()`, verify each function's API calls and normalization
- Integration test: `tests/test_music_assistant_live.py` — optional, requires live MA instance and auth token
- Manual: Verify through setup wizard connection test, then run a single-album analysis through cron
