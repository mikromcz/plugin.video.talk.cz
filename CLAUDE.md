# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is an unofficial Kodi video plugin for STANDASHOW.cz (formerly TALK.cz / TALKTV.cz), a Czech podcast platform. The plugin provides access to premium content for authenticated users. The project was developed primarily using Claude.AI and serves subscribers of the platform.

In December 2026 the site was rebuilt as https://www.standashow.cz and the plugin was rewritten for it (v2.0.0). The addon ID and folder stay `plugin.video.talk.cz` so existing installs and settings carry over; the display name is STANDASHOW.

## Architecture

### Entry Point & Routing
- `addon.py` - Main entry point containing the router that handles all actions and URL parameters
- `resources/lib/constants.py` - Addon globals, site URL, main menu, and per-playlist extras (cast, archive show icons)

### Core Modules
- `resources/lib/scraper.py` - **All HTML parsing for standashow.cz.** Pure functions, no Kodi imports, so they can be tested outside Kodi (`dev/test_parser.py` against pages saved in `dev/standashow.cz/`)
- `resources/lib/auth.py` - Authentication (PHPSESSID cookie), plus `fetch_page()` / `fetch_ajax()` helpers for site requests
- `resources/lib/menu.py` - Main menu, playlists, paginated video listings, "Standa doporučuje"
- `resources/lib/video.py` - Playback (Bunny Stream HLS/MP4), quality selection, web resume, live streams, `ProgressMonitor`
- `resources/lib/hlsproxy.py` - Local HTTP proxy for HLS playback (retries Bunny's passing 502s, segment fallback to another quality)
- `resources/lib/search.py` - Search (`/hledani?q=...`, single page of results)
- `resources/lib/standanews.py` - STANDANEWS section (news, announced streams, blog)
- `resources/lib/monitor.py` - Background STANDANEWS monitor
- `resources/lib/cache.py` - Cache of video descriptions/dates, keyed by video ID
- `resources/lib/webconfig.py` - Web server for easier PHPSESSID configuration (one-time access code, stops after saving or 10 minutes)
- `resources/lib/utils.py` - Logging, plugin URLs, image paths, cast lookup, `set_episode_info()` (video metadata shared by listings and the player), brand colouring

### The standashow.cz site
Server-rendered Nette app with Naja for AJAX. Key facts the code relies on:
- **Video cards** share one markup everywhere: `a[data-video-preview-card]` with `href="/video-<publicId>"`, a thumbnail `<img>` (plus a `data-video-preview` hover image), title `<p>` and duration `<span>` (`1:22:47`)
- **Pagination** is a Nette signal: each page links to the next with `a[data-load-more-trigger]` (`/videa?page=2&do=loadMore`). It must be requested as AJAX (`X-Requested-With: XMLHttpRequest`) and returns JSON `{"snippets": {"snippet--videoItems": ..., "snippet--videoControls": ...}}`. Plain `?page=N` is ignored. Always follow the returned link (it carries `loadedPages`) rather than building page URLs
- **Signals need the `_nss` cookie** (Nette same-site check) or the site answers with a redirect. `auth.new_session()` sets it next to PHPSESSID
- **Video page** (`/video-<id>`): `iframe[data-video-player-frame]` holds `data-video-player-src` (signed Bunny embed URL), `data-video-public-id`, `data-duration-seconds`, `data-server-position` (web resume position), `data-progress-url`. Description in `[data-description-full]` (date span + markdown blocks, including the chapter list)
- **Playback**: the embed page (`player.mediadelivery.net/embed/...`) contains the signed HLS master `https://vz-.../bcdn_token=.../<guid>/playlist.m3u8`. The token is in the path, so `<height>p/video.m3u8` variants and `play_<height>p.mp4` files next to it are signed too (240p-1080p). The embed page needs `Referer: https://www.standashow.cz/` (newer Bunny library, 403 without it); the playlists, segments and MP4s don't. Bunny sometimes fails to serve one variant playlist (seen: `720p/video.m3u8` → 502 while its segments exist), and inputstream.adaptive then fails the whole video, so `video.resolve_stream()` checks every variant playlist first. Single segments also answer 502 now and then (minutes later they load), and inputstream.adaptive ends playback after six retries within ~3 s. So all HLS goes through `hlsproxy` on `http://127.0.0.1:<random port>` + the signed CDN path (relative playlist URIs resolve to the proxy as is): it retries 5xx/network errors for up to 10 s (under Kodi's 20 s low-speed timeout), then serves the same `videoN.ts` from the nearest other quality (Bunny cuts all qualities at the same points), and leaves broken variants out of the master so Auto stays adaptive. The proxy lives in the plugin process (Kodi waits on its threads) and stops once playback ends or another stream plays. MP4 is played directly
- **Progress sync**: POST form data `positionSeconds`, `watchTimeSeconds` (seconds actually watched this session), `durationSeconds` to `/video-<id>?do=progress` as AJAX; every 20 watched seconds, once more on stop, and position 0 when finished (mirrors the site's player)
- **Logged-in check**: pages contain `?do=logout` only for a logged-in user
- **Session cookie**: PHPSESSID has `Max-Age` 90 days. If the server hands out a new PHPSESSID on a logged-in page, `auth.remember_rotated_cookie()` saves it to the `session_cookie` setting (called from `get_session()` and `fetch_page()`); an anonymous page never overwrites the setting
- **STANDANEWS post** (`/standanews/<slug>`, login only): rendered into `#snippet--standanewsDetailModal`: an `<article>` with h1, date `<p>` and the text as `.markdown-content` twice (one copy in a `hidden` wrapper), then comments as `article#comment-<id>` (author `<strong>`, `<time datetime>` in UTC, text `<p>` with line breaks, likes in the like button). Replies carry an `ml-8` class and follow their parent. All comments are on the page, no paging. Shown in a text viewer with commenters' names in green
- **Live stream**: while live, the homepage's first `<section>` is a hero with a `LIVE` badge; for subscribers it links to the YouTube stream
- **Login form** uses ALTCHA (proof-of-work). The user decided to stay with cookie-only login and not automate it

### Authentication System
The plugin uses PHPSESSID cookie-only authentication. Two setup methods:
1. Web configuration interface (preferred) - `webconfig.py` runs a local HTTP server with auto-shutdown
2. Manual cookie extraction from browser DevTools

Key auth patterns:
- `require_session()` - standard way to get an authenticated session; shows error dialog if cookie is invalid/expired. Used by all menu/listing functions
- `get_session()` - silent session retrieval (used internally by monitor.py, video.py)

### Menu Structure
Main categories defined in `constants.MENU_CATEGORIES`:
- STANDANEWS
- Nejnovější videa (`/videa`)
- Standa doporučuje (homepage section)
- Playlisty (scraped from `/playlisty`, each a paginated listing)
- Hledat
- Živě (via YouTube plugin) - public "Čumil stream" and VIP stream for subscribers. YouTube addon 8+ (rewrite) has no `/channel/<id>/live/` route, so Čumil opens the channel page there (Live row, depending on its "channel rows" setting); older versions get the live listing. `/play/?video_id=` (VIP) works in both

### Video Streaming & Progress Monitoring
- `preferred_stream` (HLS/MP4) and `video_quality` (Auto/1080p...240p) apply to both: HLS+Auto plays the adaptive master playlist; a fixed quality plays that variant/MP4 or the nearest lower one the video has (read from the master playlist)
- `video.py` contains `ProgressMonitor` class that extends `xbmc.Player` with threaded progress tracking
- One `ProgressMonitor` per plugin process (module-level singleton); a new `start()` stops the previous thread with a 3 s join timeout
- Kodi's own resume point is never overwritten from the web; the web position is offered via the "Pokračovat od pozice na webu" context menu item

### Background Monitoring System
- `monitor.py` contains `NewsMonitor` class for background STANDANEWS monitoring
- Runs in daemon thread with configurable intervals (1-48 hours)
- Uses `xbmc.Monitor().waitForAbort()` instead of `time.sleep()` for Kodi-friendly shutdown
- `_should_stop()` helper checks both the `running` flag and `abortRequested()` for clean Kodi exit
- Maintains session keep-alive functionality
- Smart notification system that avoids interrupting video playback (toast with addon icon during playback, modal dialog otherwise)
- Implements pending notification queue for post-playback display
- **Singleton guard (three layers)**:
  1. `_KODI_WINDOW = xbmcgui.Window(10000)` property (`_MONITOR_PROP`) — persists in Kodi's C++ memory across Python context restarts (`reuselanguageinvoker=false`), primary cross-invocation guard
  2. `_monitor_lock` threading lock — in-process guard for the same Python context
  3. Save the last seen title to settings *before* showing notification — prevents duplicate dialogs from race between multiple threads detecting the same new item
- `_KODI_WINDOW.clearProperty(_MONITOR_PROP)` called at the end of `_monitor_loop()` to release the guard on clean exit
- The last seen title (`last_standanews_title` setting) is re-read from settings on *every* check rather than held for the thread's lifetime. The manual check `check_news_now()` (STANDANEWS item context menu "Zkontrolovat STANDANEWS") runs in a different Python context than the background thread (`reuselanguageinvoker=false`), so the setting is the only shared state between them
- `_check_news()` returns `True` (new item announced), `False` (nothing new) or `None` (check failed)
- The on/off setting keeps its old ID `monitor_talknews` so existing users' choice carries over

### Common Module Patterns
- Parsing goes in `scraper.py`; Kodi modules only fetch (`auth.fetch_page` / `fetch_ajax`) and build ListItems
- All menu listing functions follow the same pattern: `require_session()` + fetch + parse + addDirectoryItem + endOfDirectory
- **Critical**: `xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)` must be called on every early-return error path inside listing functions, or Kodi will show a permanent busy spinner. This includes both explicit `return` statements and `except` handlers.

### Untrusted Input
- Paths and video IDs from `plugin://` URLs go through `scraper.is_safe_path()` (only the `do=loadMore` signal) and `scraper.is_video_id()` in the router
- The player address must pass `scraper.is_embed_url()`, image URLs must be https (`scraper.absolute_url()`)
- Requests to Bunny use `hlsproxy.cdn_session()` (`trust_env = False`), and the HLS proxy serves only the played video's directory

## Development Commands

This is a Kodi plugin with no build system. Development workflow:

### Testing & Debugging
```bash
# Offline parser tests against saved pages (needs beautifulsoup4)
python dev/test_parser.py

# Enable debug logging in plugin settings, then check Kodi logs
# Location varies by platform:
# Windows: %APPDATA%\Kodi\kodi.log
# Linux: ~/.kodi/temp/kodi.log
```

`dev/` is gitignored: the saved pages contain the user's session-specific data (signed URLs, personal RSS token), so neither they nor the test script are committed.

### Test Builds
After every finished round of changes to the addon, make an installable zip in `dist/` (gitignored):
1. Raise the last part of the version in `addon.xml` (2.0.1 → 2.0.2) and add a dated `<news>` entry in Czech
2. Build from the working copy, uncommitted changes included, with the same `export-ignore` rules as the release workflow (Git Bash; uses a temporary index, the real one stays untouched):
```bash
V=$(sed -n 's/.*<addon id=.* version="\([^"]*\)".*/\1/p' addon.xml); mkdir -p dist
export GIT_INDEX_FILE=.git/index-dist; git read-tree HEAD && git add -A && T=$(git write-tree)
rm -f .git/index-dist; unset GIT_INDEX_FILE
git -c core.autocrlf=false archive --format=zip --prefix=plugin.video.talk.cz/ --output="dist/plugin.video.talk.cz-$V.zip" "$T"
```

### Installation & Deployment
```bash
# Install as ZIP through Kodi interface or:
# Copy entire directory to Kodi addons folder:
# Windows: %APPDATA%\Kodi\addons\plugin.video.talk.cz\
# Linux: ~/.kodi/addons/plugin.video.talk.cz/
```

### Development Setup
- Kodi addon development requires Kodi installation for testing
- Use `dev/KodiPortable.exe` shortcut for development environment
- Plugin settings available at `resources/settings.xml`
- Debug logging can be enabled in plugin settings

## Key Configuration

### Required Dependencies (addon.xml)
- `xbmc.python` version 3.0.0+
- `script.module.requests` version 2.22.0+
- `script.module.beautifulsoup4` version 4.6.2+

### Session Management
- `auth.py` implements session caching with 1-hour TTL to reduce validation requests
- `require_session()` is the standard entry point for authenticated operations (shows error dialog on failure)
- `get_session()` for silent session retrieval (background monitoring, internal use); returns `None` on failure (not `False`)
- Network errors (ConnectionError) are distinguished from invalid cookies - no false "expired cookie" dialogs on network issues
- Automatic retry on transient network failures (1 retry after 2s, 10s timeout)
- Automatic session refresh during background monitoring
- **Session ownership**: the `requests.Session` object is owned and cached by `auth.py`. Other modules (e.g. `ProgressMonitor`) must not call `.close()` on the session they receive from `get_session()` — doing so would break all subsequent auth calls in the same Kodi session.

### Important Settings
- `preferred_stream` - HLS (Adaptive) vs MP4
- `video_quality` - Auto, 1080p, 720p, 480p, 360p, 240p
- `use_cache` - Enable metadata caching for performance
- `showstanda_mode` - SHOWSTANDA instead of STANDASHOW everywhere (see `utils.brand_text()`)

## File Structure Notes

- `resources/media/` - Icons and images
  - `fa-*.png` - Font Awesome solid icons for unified menu appearance
  - `creator-*.jpg` - Host photos for cast information (see `constants.PLAYLIST_EXTRAS`)
- `resources/screenshot-*.jpg` - Plugin screenshots for Kodi addon browser
- `resources/settings.xml` - Settings definition using Kodi 19+ format (version="1") with localization support
- `resources/language/` - Localization files for settings (cs_cz, en_gb, en_us — all three carry the same Czech strings)
- `dev/` - Development tools, notes, saved pages and parser tests (gitignored)

## Error Handling & Logging

### Unified Error Handling Pattern
- Consistent pattern across all modules: `log()` + `xbmcgui.Dialog().notification()`
- Czech user notifications, English developer logs
- `utils.log()` provides automatic function name detection and traceback support
- Error notifications avoid interrupting video playback
- `utils.log()` masks stream tokens and YouTube IDs (`mask_secrets()`); log exceptions from CDN requests only by type name, their text holds the signed URL
- No bare `except:` clauses — always catch specific exception types (e.g. `except (ValueError, IndexError):`, `except OSError:`)
- All HTTP calls use `timeout=10` to prevent indefinite hangs on slow connections

### ListItem & Kodi API
- Art: thumb/icon/fanart from the site. No clearlogo: the plugin used to add local PNG clearlogos, removed in 2.0.0 because they no longer showed
- Metadata via `InfoTagVideo` setters (not the deprecated `ListItem.setInfo`)
- Unique ID `standashow` = the video's public ID

## Resource Management

### Thread Safety
- Proper cleanup patterns implemented for all background threads
- `xbmc.Monitor().waitForAbort()` used in all background loops for clean Kodi shutdown
- Global singleton management with thread-safe locks
- Timeout protection for thread joins to prevent blocking

### Memory Management
- Auth session is owned by `auth.py`'s cache — never call `.close()` on it from other modules
- `auth.cookie_is_valid()` (the "test cookie" button and the web config page's test) creates its own short-lived session via context manager (`with new_session(cookie) as s:`) — this is the only place a session is explicitly closed
- Cache size management and TTL-based invalidation; the cache file is versioned and older formats are dropped

### Web Configuration Server
- `webconfig.py` provides HTTP server on configurable port (default: 47447) for PHPSESSID setup
- It is reachable by the whole network: every request needs the one-time code shown in Kodi by the "Zjistit adresu" button (`?code=` for the page, `X-Config-Code` header for POSTs; shared across invocations via a Window(10000) property), `Host` must be an IP address, POSTs need `application/json` and no foreign `Origin`. Never put the saved cookie into the page
- Stops after a cookie is saved, when the toggle is saved as off and the settings dialog is closed (Kodi saves only after closing it; the toggle may be switched on and off without ever being saved as on), or after 10 minutes
- The setting is disabled (with a notification) after a save or the timeout
- Serves HTML form at `/talk` endpoint with test and save functionality
- Enhanced socket configuration with `SO_REUSEADDR` and `SO_REUSEPORT` for port binding reliability

## Cast & Playlists

- The site doesn't say who hosts a video. `constants.PLAYLIST_EXTRAS` maps known playlist slugs (`podcasty`, `techguys`, and the TALK archive shows) to a cast
- Multi-topic news-roundup episodes (title separator normalized to `•`) get the full STANDASHOW panel; regular `podcasty` episodes only the `primary_cast`
- Outside a playlist (latest videos, search), only roundup episodes get a cast
- **TALK archiv** (`/talk-archiv`) has a tab bar (`main nav`) with the former TALK shows (`/moviewitches`, `/jadrna-veda`, `/design-talk`, `/za-hranici`). `scraper.parse_subcategories()` returns them only on the parent page (its tab is first and `aria-current`); `menu.list_videos()` adds them as subfolders above the videos, with the shows' original TALK icons (`show-*.jpg`, `image` in `PLAYLIST_EXTRAS`) and their own cast
- `utils.highlight_brand()` colours "STANDASHOW" green in texts from the site (video titles and descriptions, STANDANEWS), not in `standashow.cz` or `@StandaShow`. The `showstanda_mode` setting mirrors the site's easter egg: "STANDASHOW" becomes "SHOWSTANDA" (letter case kept). `utils.brand_text()` applies only that swap, for the plugin's own already-coloured strings (menu descriptions, studio, TV show title). STANDANEWS labels are coloured only in the listing, never in `format_news_label()`, because the monitor compares those labels with the last seen one

## Localization & Settings

Plugin is Czech-only (`lang="cs"`) as it targets Czech content exclusively.

### Settings System
- Uses Kodi 19+ settings format (`<settings version="1">`)
- Localized strings in `resources/language/resource.language.*/strings.po`
- Settings organized into categories: Přihlášení (Login), Přehrávání (Playback), Pokročilé (Advanced)
- Full description support with `help` attribute for detailed explanations
