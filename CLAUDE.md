# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is an unofficial Kodi video plugin for TALK.cz (formerly TALKTV.cz), a Czech podcast platform. The plugin provides access to premium content for authenticated users. The project was developed primarily using Claude.AI and serves subscribers of the TALK.cz platform.

## Architecture

### Entry Point & Routing
- `addon.py` - Main entry point containing the router that handles all actions and URL parameters
- `resources/lib/constants.py` - Contains addon globals, menu structures, and category definitions

### Core Modules
- `resources/lib/auth.py` - Authentication handling (PHPSESSID cookie-based)
- `resources/lib/menu.py` - Menu generation and video listing logic
- `resources/lib/video.py` - Video playback, quality selection, and streaming
- `resources/lib/search.py` - Search functionality across TALK.cz content
- `resources/lib/talknews.py` - TALKNEWS section (news articles and updates)
- `resources/lib/cache.py` - Caching system for video metadata and performance
- `resources/lib/webconfig.py` - Web server for easier PHPSESSID configuration (auto-shutdown after 10 minutes)
- `resources/lib/utils.py` - Utility functions for data processing and formatting

### Authentication System
The plugin uses PHPSESSID cookie-only authentication (email/password login is not possible due to reCAPTCHA). Two setup methods:
1. Web configuration interface (preferred) - `webconfig.py` runs a local HTTP server with auto-shutdown
2. Manual cookie extraction from browser DevTools

Key auth patterns:
- `require_session()` - standard way to get an authenticated session; shows error dialog if cookie is invalid/expired. Used by all menu/listing functions
- `get_session()` - silent session retrieval (used internally by monitor.py, video.py)

### Menu Structure
Main categories defined in `constants.py`:
- TALKNEWS - News and updates
- Latest Videos, Popular Videos, Top Videos
- Continue Watching (cross-platform position sync)
- Creators (STANDASHOW, TECH GUYS, JADRNÁ VĚDA, etc.)
- Archive & Video Lists
- Search functionality
- Live streams (via YouTube plugin) - both public "Čumil stream" and VIP stream for subscribers

### Video Streaming & Progress Monitoring
- Supports both HLS (adaptive) and MP4 streams with quality selection, controlled by `preferred_stream` setting
- Features YouTube part skipping and position synchronization with the web platform
- `video.py` contains `ProgressMonitor` class that extends `xbmc.Player` with threaded progress tracking
- Progress monitoring uses singleton pattern with proper resource cleanup and thread management
- Implements context manager pattern (`__enter__`/`__exit__`) for safe resource handling
- Auto-cleanup with destructor methods and timeout protection for thread joins

### Background Monitoring System
- `monitor.py` contains `TalkNewsMonitor` class for background TALKNEWS monitoring
- Runs in daemon thread with configurable intervals (1-48 hours)
- Uses `xbmc.Monitor().waitForAbort()` instead of `time.sleep()` for Kodi-friendly shutdown
- `_should_stop()` helper checks both the `running` flag and `abortRequested()` for clean Kodi exit
- Maintains session keep-alive functionality
- Smart notification system that avoids interrupting video playback (toast with addon icon during playback, modal dialog otherwise)
- Implements pending notification queue for post-playback display
- **Singleton guard (three layers)**:
  1. `_KODI_WINDOW = xbmcgui.Window(10000)` property (`_MONITOR_PROP`) — persists in Kodi's C++ memory across Python context restarts (`reuselanguageinvoker=false`), primary cross-invocation guard
  2. `_monitor_lock` threading lock — in-process guard for the same Python context
  3. Save `last_seen_title` to settings *before* showing notification — prevents duplicate dialogs from race between multiple threads detecting the same new item
- `_KODI_WINDOW.clearProperty(_MONITOR_PROP)` called at the end of `_monitor_loop()` to release the guard on clean exit
- `last_seen_title` is re-read from settings on *every* check rather than held for the thread's lifetime. the manual check `check_talknews_now()` (TALKNEWS item context menu "Zkontrolovat TalkNews") runs in a different Python context than the background thread (`reuselanguageinvoker=false`), so the setting is the only shared state between them
- `_check_talknews()` returns `True` (new item announced), `False` (nothing new) or `None` (check failed)

### Common Module Patterns
- `_API_HEADERS` constant in `menu.py` for TALK.cz AJAX API requests
- All menu listing functions follow the same pattern: `require_session()` + fetch + parse + addDirectoryItem + endOfDirectory
- **Critical**: `xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)` must be called on every early-return error path inside listing functions, or Kodi will show a permanent busy spinner. This includes both explicit `return` statements and `except` handlers.

## Development Commands

This is a Kodi plugin with no build system. Development workflow:

### Testing & Debugging
```bash
# Enable debug logging in plugin settings, then check Kodi logs
# Location varies by platform:
# Windows: %APPDATA%\Kodi\kodi.log
# Linux: ~/.kodi/temp/kodi.log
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

### Authentication Setup
Users must provide PHPSESSID cookie from authenticated TALK.cz session:
1. Via web configuration interface (preferred) - `webconfig.py` runs local HTTP server with auto-shutdown after 10 minutes
2. Manual DevTools extraction

### Session Management
- `auth.py` implements session caching with 1-hour TTL to reduce validation requests
- `require_session()` is the standard entry point for authenticated operations (shows error dialog on failure)
- `get_session()` for silent session retrieval (background monitoring, internal use); returns `None` on failure (not `False`)
- Network errors (ConnectionError) are distinguished from invalid cookies - no false "expired cookie" dialogs on network issues
- Automatic retry on transient network failures (1 retry after 2s, 10s timeout)
- Automatic session refresh during background monitoring
- Thread-safe session management with proper cleanup
- **Session ownership**: the `requests.Session` object is owned and cached by `auth.py`. Other modules (e.g. `ProgressMonitor`) must not call `.close()` on the session they receive from `get_session()` — doing so would break all subsequent auth calls in the same Kodi session.

### Important Settings
- `preferred_stream` - HLS (Adaptive) vs MP4
- `video_quality` - Auto, 1080p, 720p, 480p, 360p, 240p
- `skip_yt_time` - Minutes to skip YouTube portion (default: 22)
- `use_cache` - Enable metadata caching for performance

## API Integration

The plugin scrapes TALK.cz website and uses internal JSON APIs:
- Main video listings: `/srv/videos/home`
- Search: Various search endpoints
- Position tracking: `/srv/log-time` for watch progress sync
- Pagination: Different patterns for different content types

## File Structure Notes

- `resources/media/` - Custom icons and images for shows/categories
  - `fa-*.png` - Font Awesome solid icons for unified menu appearance
  - `creator-*.jpg` - Creator profile images for cast information
- `resources/screenshot-*.jpg` - Plugin screenshots for Kodi addon browser
- `resources/settings.xml` - Settings definition using Kodi 19+ format (version="1") with localization support
- `resources/language/` - Localization files for settings (cs_cz, en_gb, en_us)
- `dev/` - Development tools, notes, and shortcuts
- `dev/NOTES.md` - Detailed development notes and API documentation

## Error Handling & Logging

### Unified Error Handling Pattern
- Consistent pattern across all modules: `log()` + `xbmcgui.Dialog().notification()`
- Czech user notifications, English developer logs
- `utils.log()` provides automatic function name detection and traceback support
- Error notifications avoid interrupting video playback
- No bare `except:` clauses — always catch specific exception types (e.g. `except (ValueError, IndexError):`, `except OSError:`)
- All HTTP calls use `timeout=10` to prevent indefinite hangs on slow connections

### ListItem Enhancement & Kodi API Updates
Recent improvements to Kodi integration include:
- Enhanced art properties (fanart, poster) for better visual presentation
- Rich metadata (genres, studios, countries, year extraction)
- Custom properties for advanced Kodi skins
- Unique IDs for external tool integration
- Cast member integration with profile images
- Migration from deprecated API methods:
  - `ListItem.setInfo("video", {...})` replaced with `InfoTagVideo` methods
  - `ListItem.setProperty("StartOffset", ...)` replaced with `InfoTagVideo.setResumePoint()`
  - `ListItem.setProperty("TotalTime", ...)` replaced with `InfoTagVideo.setResumePoint()`

## Resource Management

### Thread Safety
- Proper cleanup patterns implemented for all background threads
- `xbmc.Monitor().waitForAbort()` used in all background loops for clean Kodi shutdown
- Context manager support for `ProgressMonitor` class
- Global singleton management with thread-safe locks
- Timeout protection for thread joins to prevent blocking

### Memory Management
- Auth session is owned by `auth.py`'s cache — never call `.close()` on it from other modules
- `webconfig.py` test handler creates its own short-lived `requests.Session()` via context manager (`with requests.Session() as s:`) — this is the only place a session is explicitly closed
- Destructor methods (`__del__`) for automatic resource cleanup
- Cache size management and TTL-based invalidation

### Web Configuration Server
- `webconfig.py` provides HTTP server on configurable port (default: 47447) for PHPSESSID setup
- Server includes auto-shutdown after 10 minutes to prevent resource waste
- Automatic setting disable when timeout occurs with user notification
- Serves HTML form at `/talk` endpoint with test and save functionality
- Enhanced socket configuration with `SO_REUSEADDR` and `SO_REUSEPORT` for port binding reliability

## Cast & Creator System

### Cast Member Integration
- `constants.py` defines cast members in dictionary format with optional profile images and YouTube channel URLs
- `utils.get_creator_cast()` supports both legacy string format and new dictionary format for backward compatibility
- Cast members appear in video information with profile pictures located in `resources/media/creator-*.jpg`
- Context menu integration allows jumping to creator's YouTube channel when available

### Image Naming Convention
Creator profile images follow the pattern: `creator-[name-with-hyphens].jpg`
- Examples: `creator-standa-hruska.jpg`, `creator-kicom.jpg`, `creator-leos-kysa.jpg`
- Menu icons use Font Awesome solid style: `fa-[icon-name]-solid-full.png`
- Images are automatically converted to full Kodi paths via `utils.get_image_path()`
- Missing images gracefully fall back to empty string without breaking functionality

### YouTube Integration
- Live streams support both public "Čumil stream" (via YouTube plugin) and VIP stream for subscribers
- VIP stream detection via scraping TALK.cz homepage for active stream link
- Context menu option to open creator's YouTube channel directly from video list
- YouTube channel URLs stored in creator definitions in `constants.py`

## Localization & Settings

Plugin is Czech-only (`lang="cs"`) as it targets Czech TALK.cz content exclusively.

### Settings System
- Uses Kodi 19+ settings format (`<settings version="1">`)
- Localized strings in `resources/language/resource.language.*/strings.po`
- Settings organized into categories: Základní (Basic), Pokročilé (Advanced), Přehrávání (Playback)
- Full description support with `help` attribute for detailed explanations