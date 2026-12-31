import sys
from urllib.parse import parse_qsl
import xbmc
import xbmcgui
import xbmcplugin
from resources.lib.auth import test_session
from resources.lib.cache import clear_cache
from resources.lib.constants import _ADDON, _HANDLE
from resources.lib.menu import list_menu, list_videos, list_playlists, list_recommended
from resources.lib.scraper import is_safe_path, is_video_id
from resources.lib.search import search
from resources.lib.standanews import list_standanews, show_post
from resources.lib.utils import log, get_ip
from resources.lib.video import play_video, select_quality, yt_live, yt_vip_stream, resume_from_web
from resources.lib.monitor import start_monitor, check_news_now

# Actions that take no parameters
_SIMPLE_ACTIONS = {
    'playlists': list_playlists,
    'recommended': list_recommended,
    'search': search,
    'standanews': list_standanews,
    'check_standanews': check_news_now,
    'live': yt_live,
    'vip_stream': yt_vip_stream,
    'test_session': test_session,
    'clear_cache': clear_cache,
    'get_ip': get_ip,
}

# Actions that take a single video_id parameter and call func(video_id)
_VIDEO_ACTIONS = {
    'select_quality': select_quality,
    'resume_web': resume_from_web,
}

def _end_failed_directory():
    """
    Close the directory as failed so Kodi doesn't sit on a busy spinner.

    Only meaningful when the addon was invoked to build a listing; RunPlugin()
    calls get handle -1, where endOfDirectory() has nothing to close.
    """

    if _HANDLE >= 0:
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)

def router(paramstring):
    """
    Routes the request based on the provided query parameters

    Args:
        paramstring (str): The URL query parameters
    """

    try:
        params = dict(parse_qsl(paramstring[1:]))
        log(f"Router received params: {params}", xbmc.LOGINFO)

        if not params:
            list_menu()
            return

        action = params.get('action', '')

        if action in _SIMPLE_ACTIONS:
            _SIMPLE_ACTIONS[action]()
            return

        # Paginated video listing ('/videa', '/podcasty', next pages...)
        if action == 'listing':
            path = params.get('path', '')
            if not is_safe_path(path):
                log(f"Invalid listing path: {path}", xbmc.LOGERROR)
                _end_failed_directory()
                return
            list_videos(path, params.get('playlist'), params.get('title'))
            return

        if action == 'play':
            video_id = params.get('video_id')
            if not is_video_id(video_id):
                log("Missing or invalid video_id parameter", xbmc.LOGERROR)
                xbmcplugin.setResolvedUrl(_HANDLE, False, xbmcgui.ListItem())
                return

            start_time = params.get('start_time')
            if start_time is not None:
                try:
                    start_time = int(start_time)
                except ValueError:
                    start_time = None
            play_video(video_id, params.get('quality'), start_time)
            return

        if action in _VIDEO_ACTIONS:
            video_id = params.get('video_id')
            if not is_video_id(video_id):
                log("Missing or invalid video_id parameter", xbmc.LOGERROR)
                return
            _VIDEO_ACTIONS[action](video_id)
            return

        if action == 'standanews_post':
            path = params.get('path', '')
            if not path.startswith('/standanews/') or not is_safe_path(path):
                log(f"Invalid STANDANEWS path: {path}", xbmc.LOGERROR)
                return
            show_post(path, params.get('title', ''), params.get('text', ''))
            return

        log(f"Unrecognized action: {action}", xbmc.LOGERROR)
        _end_failed_directory()

    except Exception as e:
        log(f"Error in router: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Chyba při zpracování požadavku')
        _end_failed_directory()

if __name__ == '__main__':
    """
    Entry point for the addon, route the request based on the parameters

    The addon can be started with the following parameters:
    - action: The action to perform
    - path: Site path of a video listing ('/videa', '/podcasty?page=2&do=loadMore')
    - playlist: Playlist slug of a listing ('podcasty')
    - video_id: Public ID of a video to play ('xFrBWp6BK')
    - quality: The quality of the video to play
    - start_time: Position in seconds to start playback from
    """

    # Only import and start web server if enabled
    if _ADDON.getSettingBool('enable_config_page'):
        try:
            from resources.lib.webconfig import start_server_thread

            start_server_thread()
            log("Config web server thread started", xbmc.LOGINFO)
        except Exception as e:
            log(f"Failed to start config web server: {str(e)}", xbmc.LOGERROR)

    # Start STANDANEWS monitor if enabled
    try:
        start_monitor()
    except Exception as e:
        log(f"Failed to start STANDANEWS monitor: {str(e)}", xbmc.LOGERROR)

    # Route the request based on the parameters
    router(sys.argv[2])
