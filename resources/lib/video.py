import re
import threading
from concurrent.futures import ThreadPoolExecutor
import time
import requests
import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
from .auth import AJAX_HEADERS, get_session, require_session, fetch_page
from .constants import _HANDLE, _ADDON, BASE_URL, YT_CHANNEL_ID
from .hlsproxy import cdn_session, start_proxy
from .scraper import (is_embed_url, parse_video_page, parse_embed_playlist, parse_hls_resolutions,
                      parse_live_stream, youtube_video_id)
from .utils import get_url, log, get_image_path, format_time, brand_text, set_episode_info

# Index matches the 'video_quality' setting
_QUALITIES = ['Auto', '1080p', '720p', '480p', '360p', '240p']

# Report progress to the web after this many seconds of actual watching
# (the site's own player uses the same interval)
_REPORT_EVERY = 20

# Global progress monitor instance
_progress_monitor = None
_monitor_lock = threading.Lock()

def _addon_installed(addon_id):
    """True when the addon is installed and enabled."""
    try:
        xbmcaddon.Addon(addon_id)
        return True
    except RuntimeError:
        return False

def _pick_height(available, requested):
    """
    Choose a resolution height from the available ones.

    Args:
        available (list): Heights, highest first, e.g. [1080, 720, 480]
        requested (str): 'Auto' or e.g. '720p'

    Returns:
        int: The requested height, else the best one below it, else the lowest
        available. For 'Auto' the highest available.
    """
    if requested == 'Auto':
        return available[0]
    wanted = int(requested.rstrip('p'))
    lower = [h for h in available if h <= wanted]
    return lower[0] if lower else available[-1]

def _working_heights(base_url, heights):
    """
    Heights whose HLS variant playlist can actually be downloaded.

    Bunny sometimes fails to serve a single variant playlist of a video
    (e.g. '720p/video.m3u8' answering 502 while the others work).
    inputstream.adaptive gives up on the whole video when its first pick is
    such a variant, so the variants are checked up front.

    Args:
        base_url (str): Signed URL of the video's directory (ends with '/')
        heights (list): Heights from the master playlist

    Returns:
        list: The working heights, in the same order
    """

    def _ok(height):
        try:
            with cdn_session() as session:
                return session.get(f'{base_url}{height}p/video.m3u8', timeout=10).status_code == 200
        except requests.exceptions.RequestException:
            return False

    with ThreadPoolExecutor(max_workers=len(heights)) as executor:
        results = list(executor.map(_ok, heights))
    return [height for height, ok in zip(heights, results) if ok]

def resolve_stream(embed_url, requested_quality, prefer_hls):
    """
    Turn a Bunny Stream embed URL into a playable stream URL.

    The embed page holds the signed HLS master playlist
    (https://vz-.../bcdn_token=.../<guid>/playlist.m3u8). The token is part of
    the path, so the quality variants ('720p/video.m3u8') and MP4 renditions
    ('play_720p.mp4') next to it are signed too.

    Args:
        embed_url (str): player.mediadelivery.net/embed/... URL from the video page
        requested_quality (str): 'Auto' or e.g. '720p'
        prefer_hls (bool): HLS (True) or MP4 (False)

    Returns:
        dict: url, hls (bool), heights (working qualities, highest first),
        broken (qualities whose HLS playlist fails); None when the stream
        wasn't found
    """

    if not is_embed_url(embed_url):
        log("Unexpected player address on video page", xbmc.LOGERROR)
        return None

    with cdn_session() as session:
        embed = session.get(embed_url, headers={'Referer': BASE_URL + '/'}, timeout=10)
    if embed.status_code != 200:
        log(f"Failed to fetch player embed: {embed.status_code}", xbmc.LOGERROR)
        return None

    master_url = parse_embed_playlist(embed.text)
    if not master_url:
        log("HLS playlist not found in player embed", xbmc.LOGERROR)
        return None

    # See which resolutions this video has
    base_url = master_url[:-len('playlist.m3u8')]
    available = []
    try:
        with cdn_session() as session:
            master = session.get(master_url, timeout=10)
        if master.status_code == 200:
            available = parse_hls_resolutions(master.text)
    except requests.exceptions.RequestException as e:
        log(f"Failed to read HLS playlist: {type(e).__name__}", xbmc.LOGWARNING)

    if not available:
        log("No resolution info, falling back to adaptive HLS", xbmc.LOGWARNING)
        return {'url': master_url, 'hls': True, 'heights': [], 'broken': []}

    broken = []
    if prefer_hls:
        working = _working_heights(base_url, available)
        broken = [height for height in available if height not in working]
        if broken:
            log(f"Broken HLS variants {broken}, working: {working}", xbmc.LOGWARNING)
        if not working:
            # Nothing to choose from; let the player try and report the error
            return {'url': master_url, 'hls': True, 'heights': available, 'broken': []}
        available = working
        # Adaptive HLS (the proxy leaves broken variants out of the master)
        if requested_quality == 'Auto':
            log(f"Adaptive HLS, qualities: {available}", xbmc.LOGINFO)
            return {'url': master_url, 'hls': True, 'heights': available, 'broken': broken}

    height = _pick_height(available, requested_quality)
    log(f"Selected {height}p ({'HLS' if prefer_hls else 'MP4'}), available: {available}", xbmc.LOGINFO)
    if prefer_hls:
        url = f'{base_url}{height}p/video.m3u8'
    else:
        url = f'{base_url}play_{height}p.mp4'
    return {'url': url, 'hls': prefer_hls, 'heights': available, 'broken': broken}

def play_video(video_id, requested_quality=None, start_time=None):
    """
    Play a video with optional quality and start time

    Args:
        video_id (str): Public video ID, e.g. 'xFrBWp6BK' (standashow.cz/video-xFrBWp6BK)
        requested_quality (str): Optional quality (Auto, 1080p, 720p, 480p, 360p, 240p)
        start_time (int): Optional start time in seconds for video playback
    """

    session = require_session()
    if not session:
        xbmcplugin.setResolvedUrl(_HANDLE, False, xbmcgui.ListItem())
        return

    try:
        log(f"Attempting to play video: {video_id}", xbmc.LOGINFO)
        html = fetch_page(session, f'/video-{video_id}')
        if html is None:
            xbmcplugin.setResolvedUrl(_HANDLE, False, xbmcgui.ListItem())
            return

        details = parse_video_page(html)
        if not details['embed_url']:
            log("No player on video page (subscription required?)", xbmc.LOGERROR)
            xbmcgui.Dialog().notification('Video není dostupné', 'Přehrávač nenalezen, je předplatné aktivní?', xbmcgui.NOTIFICATION_ERROR)
            xbmcplugin.setResolvedUrl(_HANDLE, False, xbmcgui.ListItem())
            return

        # Stream type and quality preferences
        prefer_hls = _ADDON.getSettingInt('preferred_stream') == 0  # 0=HLS, 1=MP4
        if not requested_quality:
            quality_index = _ADDON.getSettingInt('video_quality')
            requested_quality = _QUALITIES[quality_index] if 0 <= quality_index < len(_QUALITIES) else 'Auto'

        stream = resolve_stream(details['embed_url'], requested_quality, prefer_hls)
        if not stream:
            xbmcgui.Dialog().notification('Chyba', 'Nepodařilo se načíst stream videa', xbmcgui.NOTIFICATION_ERROR)
            xbmcplugin.setResolvedUrl(_HANDLE, False, xbmcgui.ListItem())
            return

        stream_url, is_hls = stream['url'], stream['hls']
        if is_hls:
            # Rides out Bunny's passing 502s on single segments (see hlsproxy)
            stream_url = start_proxy(stream_url, stream['heights'], stream['broken'])

        play_item = xbmcgui.ListItem(path=stream_url)
        if is_hls:
            play_item.setMimeType('application/vnd.apple.mpegurl')
            if _addon_installed('inputstream.adaptive'):
                play_item.setProperty('inputstream', 'inputstream.adaptive')
        else:
            play_item.setMimeType('video/mp4')
        play_item.setContentLookup(False)

        try:
            set_episode_info(play_item, video_id, details['title'], details['description'],
                             details['duration'], details['date'])
        except Exception as e:
            log(f"Failed to set video metadata: {str(e)}", xbmc.LOGWARNING)

        # Hand the video over to the progress monitor, which reports the
        # watching position back to the web
        monitor = get_progress_monitor()
        if start_time:
            monitor.initial_position = start_time
            log(f"Setting initial position to {start_time}s", xbmc.LOGINFO)
        monitor.start(video_id, details['progress_path'], details['duration'])

        xbmcplugin.setResolvedUrl(_HANDLE, True, listitem=play_item)

    except Exception as e:
        log(f"Error during video playback setup: {type(e).__name__}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Chyba při spuštění videa', xbmcgui.NOTIFICATION_ERROR)
        xbmcplugin.setResolvedUrl(_HANDLE, False, xbmcgui.ListItem())

def select_quality(video_id):
    """
    Ask for a quality, then play the video in it

    Args:
        video_id (str): Public video ID
    """

    selected = xbmcgui.Dialog().select('Vyberte kvalitu', _QUALITIES)
    if selected >= 0:  # If user didn't cancel
        xbmc.Player().play(get_url(action='play', video_id=video_id, quality=_QUALITIES[selected]))

def resume_from_web(video_id):
    """
    Play a video from the position stored on the web (where it was last
    watched on standashow.cz or another device).

    Args:
        video_id (str): Public video ID
    """

    dialog = xbmcgui.Dialog()

    try:
        session = require_session()
        if not session:
            return False

        html = fetch_page(session, f'/video-{video_id}')
        details = parse_video_page(html) if html else None
        if details is None:
            dialog.notification('Chyba', 'Nepodařilo se načíst video')
            return False

        position = details['position']
        if position > 0:
            if dialog.yesno('Pokračovat v přehrávání', f'Chcete pokračovat v přehrávání od času {format_time(position)}?'):
                # Pass the start time as a URL parameter so play_video() can seek to it
                # once playback begins (a resume point set on this outer ListItem would be
                # discarded, since Kodi re-invokes the plugin to resolve the actual stream
                # and only the ListItem passed to setResolvedUrl() there is used).
                xbmc.Player().play(get_url(action='play', video_id=video_id, start_time=position))
                return True
            return False

        if dialog.yesno('Přehrát od začátku', 'Žádná uložená pozice sledování na webu.\nChcete spustit přehrávání od začátku?'):
            xbmc.Player().play(get_url(action='play', video_id=video_id))
            return True
        return False

    except Exception as e:
        log(f'Error in resume_from_web: {str(e)}', xbmc.LOGERROR)
        dialog.notification('Chyba', 'Nepodařilo se pokračovat od pozice na webu')
        return False

def _require_youtube_addon():
    """
    Check if the YouTube addon is installed, showing an error dialog if not.

    Returns:
        bool: True if the YouTube addon is available
    """
    if _addon_installed('plugin.video.youtube'):
        return True
    log("YouTube addon not installed", xbmc.LOGERROR)
    xbmcgui.Dialog().ok('Chyba', 'Doplněk YouTube není nainstalován, nainstalujte jej pro zobrazení živých streamů.')
    return False

def _youtube_channel_live_url():
    """
    plugin:// URL of the STANDASHOW channel's live streams in the YouTube addon.

    The YouTube addon 8 (a rewrite, beta as of December 2026) dropped the
    '/channel/<id>/live/' route: it logs "unknown route" and shows nothing.
    There it opens the channel page instead, which shows a Live row
    (depending on the addon's "channel rows" setting). Older versions keep
    the live-only listing.
    """
    version = xbmcaddon.Addon('plugin.video.youtube').getAddonInfo('version')
    match = re.match(r'(\d+)', version)
    if match and int(match.group(1)) >= 8:
        return f'plugin://plugin.video.youtube/channel/{YT_CHANNEL_ID}/'
    return f'plugin://plugin.video.youtube/channel/{YT_CHANNEL_ID}/live/'

def yt_live():
    """
    Directory with the two live stream options: public (Čumil) and VIP

    Note: This function requires the YouTube addon to be installed
    """

    try:
        if not _require_youtube_addon():
            xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
            return False

        image_path = get_image_path('fa-video-solid-full.png')

        # Public live streams on the STANDASHOW YouTube channel
        list_item_public = xbmcgui.ListItem(label='Čumil stream')
        list_item_public.setArt({'thumb': image_path, 'icon': image_path})
        info_tag_public = list_item_public.getVideoInfoTag()
        info_tag_public.setTitle('Čumil stream')
        info_tag_public.setPlot(brand_text('Veřejné živé streamy na YouTube kanálu [COLOR limegreen]STANDASHOW[/COLOR].\n\n[COLOR slategrey]Poznámka: Otevře kanál @StandaShow v doplňku YouTube (v nové verzi doplňku je přenos v řádku Live).[/COLOR]'))
        xbmcplugin.addDirectoryItem(_HANDLE, _youtube_channel_live_url(), list_item_public, isFolder=True)

        # VIP stream: linked from the homepage while it's live
        list_item_vip = xbmcgui.ListItem(label='VIP stream')
        list_item_vip.setArt({'thumb': image_path, 'icon': image_path})
        info_tag_vip = list_item_vip.getVideoInfoTag()
        info_tag_vip.setTitle('VIP stream')
        info_tag_vip.setPlot(brand_text('Exkluzivní VIP stream pro předplatitele [COLOR limegreen]STANDASHOW[/COLOR].\n\n[COLOR slategrey]Poznámka: Stream musí být aktivní na standashow.cz (označený jako LIVE na hlavní stránce).[/COLOR]'))
        xbmcplugin.addDirectoryItem(_HANDLE, get_url(action='vip_stream'), list_item_vip, isFolder=False)

        xbmcplugin.setPluginCategory(_HANDLE, 'Živě')
        xbmcplugin.setContent(_HANDLE, 'files')
        xbmcplugin.endOfDirectory(_HANDLE)
        return True

    except Exception as e:
        log(f'Error in yt_live: {str(e)}', xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Nepodařilo se načíst živé přenosy')
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
        return False

def yt_vip_stream():
    """
    Find the VIP stream on the standashow.cz homepage and open it in the
    YouTube addon. While a stream is live, the homepage hero carries a LIVE
    badge and links subscribers straight to the YouTube stream.
    """

    try:
        if not _require_youtube_addon():
            return False

        session = require_session()
        if not session:
            return False

        log("Looking for VIP stream on the homepage", xbmc.LOGINFO)
        html = fetch_page(session, '/')
        if html is None:
            xbmcgui.Dialog().notification('Chyba', 'Nepodařilo se načíst hlavní stránku')
            return False

        live = parse_live_stream(html)
        video_id = youtube_video_id(live['youtube_url']) if live and live['youtube_url'] else None
        if not video_id:
            log(f"No live YouTube link on homepage: {live}", xbmc.LOGINFO)
            xbmcgui.Dialog().notification('VIP stream', 'VIP stream momentálně není dostupný')
            return False

        yt_plugin_url = f'plugin://plugin.video.youtube/play/?video_id={video_id}'
        log(f"Opening VIP stream in YouTube addon: {yt_plugin_url}", xbmc.LOGINFO)

        list_item = xbmcgui.ListItem(label=live['title'] or 'VIP stream')
        list_item.setArt({'thumb': live['image']})
        xbmc.Player().play(item=yt_plugin_url, listitem=list_item)
        return True

    except Exception as e:
        log(f'Error in yt_vip_stream: {str(e)}', xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Chyba při načítání VIP streamu')
        return False

def get_progress_monitor():
    """
    Get or create the progress monitor singleton instance.
    """
    global _progress_monitor
    with _monitor_lock:
        if _progress_monitor is None:
            _progress_monitor = ProgressMonitor()
            log("Created new ProgressMonitor instance", xbmc.LOGINFO)
        return _progress_monitor

class ProgressMonitor(xbmc.Player):
    """
    Tracks playback and reports the watching position to standashow.cz, the
    same way the site's own player does: a POST to /video-ID?do=progress with
    positionSeconds, watchTimeSeconds (seconds actually watched in this
    session) and durationSeconds, every 20 seconds of watching, plus once more
    when playback stops. Finishing a video reports position 0.

    Note: This class extends the xbmc.Player class to get playback callbacks.
    """

    def __init__(self):
        super().__init__()
        self.monitor = xbmc.Monitor()
        self.video_id = None
        self.progress_path = None
        self.duration = 0
        self.session = None
        self.stop_thread = False
        self.progress_thread = None
        self.initial_position = 0
        self._last_position = 0  # Polled every second, flushed on playback stop
        self._watch_time = 0.0
        self._final_position_sent = False
        log("ProgressMonitor initialized", xbmc.LOGINFO)

    def start(self, video_id, progress_path, duration):
        """
        Start monitoring a new video.

        Args:
            video_id (str): Public video ID
            progress_path (str): '/video-ID?do=progress' from the video page
            duration (int): Video length in seconds
        """

        try:
            # Session is owned by auth.py's cache, never closed here
            self.session = get_session()
            if not self.session:
                log("Failed to get session for monitoring", xbmc.LOGERROR)
                return
            if not progress_path:
                log("Video page has no progress URL, not reporting position", xbmc.LOGWARNING)
                return

            # Stop existing thread if running (short timeout: this runs while
            # the user is waiting for playback to start)
            self._stop_progress_thread()

            self.video_id = video_id
            self.progress_path = progress_path
            self.duration = duration
            self.stop_thread = False
            self._last_position = 0
            self._watch_time = 0.0
            self._final_position_sent = False
            self.progress_thread = threading.Thread(target=self.monitor_progress)
            self.progress_thread.daemon = True
            self.progress_thread.start()
            log(f"Started progress monitoring thread for video {video_id}", xbmc.LOGINFO)
        except Exception as e:
            log(f"Error starting monitoring: {str(e)}", xbmc.LOGERROR)

    def _stop_progress_thread(self, timeout=3.0):
        """
        Signal the progress thread to stop and wait for it, with timeout
        protection so a stuck thread can never block Kodi.
        """
        if not (self.progress_thread and self.progress_thread.is_alive()):
            return

        log("Stopping progress monitoring thread", xbmc.LOGINFO)
        self.stop_thread = True
        try:
            self.progress_thread.join(timeout=timeout)
            if self.progress_thread.is_alive():
                log("Progress thread did not stop within timeout", xbmc.LOGWARNING)
            else:
                log("Progress monitoring thread stopped successfully", xbmc.LOGINFO)
        except Exception as e:
            log(f"Error joining progress thread: {str(e)}", xbmc.LOGERROR)

    def _send_progress(self, position):
        """
        Report a playback position to standashow.cz.

        Args:
            position (float): Position in seconds; 0 marks the video as finished
        """

        if not (self.progress_path and self.session):
            return

        data = {
            'positionSeconds': str(int(position)),
            'watchTimeSeconds': str(int(self._watch_time)),
            'durationSeconds': str(int(self.duration or 0)),
        }
        try:
            log(f"Sending progress for video {self.video_id}: {data}", xbmc.LOGINFO)
            response = self.session.post(BASE_URL + self.progress_path, data=data,
                                         headers=AJAX_HEADERS, timeout=10)
            if response.status_code != 200:
                log(f"Failed to update progress: {response.status_code}", xbmc.LOGWARNING)
        except Exception as e:
            log(f"Error sending progress update: {str(e)}", xbmc.LOGWARNING)

    def _flush_final_position(self, finished=False):
        """
        Send the final position once playback ends, so the last stretch of
        watching (since the previous report) is synced to the web too.

        Args:
            finished (bool): Playback reached the end - report position 0,
                like the site does, so the video starts over next time
        """

        if self._final_position_sent or not self.video_id:
            return
        self._final_position_sent = True

        if finished:
            log(f"Video {self.video_id} finished", xbmc.LOGINFO)
            self._send_progress(0)
        elif self._last_position > 0:
            log(f"Flushing final position {int(self._last_position)}s for video {self.video_id}", xbmc.LOGINFO)
            self._send_progress(self._last_position)

    def onPlayBackStopped(self):
        """Kodi callback - the user stopped playback"""
        self._flush_final_position()

    def onPlayBackEnded(self):
        """Kodi callback - playback reached the end of the video"""
        self._flush_final_position(finished=True)

    def monitor_progress(self):
        """Monitor video progress and send updates to server with full exception protection"""
        try:
            log("Starting progress monitoring loop", xbmc.LOGINFO)
            self._monitor_progress_internal()
        except Exception as e:
            log(f"Critical error in progress monitoring: {str(e)}", xbmc.LOGERROR)
        finally:
            log("Progress monitoring thread ending", xbmc.LOGINFO)

    def _monitor_progress_internal(self):

        # Wait for playback to start
        attempt = 0
        while attempt < 15 and (not self.isPlaying() or not self.isPlayingVideo()):
            if self.monitor.waitForAbort(1) or self.stop_thread:
                return
            attempt += 1
            log(f"Waiting for playback to start (attempt {attempt})", xbmc.LOGDEBUG)

        # If we have an initial position and playback has started, seek to it
        if self.initial_position > 0 and self.isPlaying() and self.isPlayingVideo():
            log(f"Seeking to initial position: {self.initial_position}", xbmc.LOGINFO)
            self.seekTime(self.initial_position)
            self.initial_position = 0
            if self.monitor.waitForAbort(1):  # Give time for seek to complete
                return

        previous_position = None
        previous_clock = None
        since_report = 0.0

        # Poll once a second: count seconds actually watched (seeks don't
        # count, same rule as the site's player) and report every 20 of them
        while not self.monitor.abortRequested() and not self.stop_thread:
            try:
                if not self.isPlaying():
                    return
                position = self.getTime()
            except RuntimeError:
                # getTime() throws once playback is gone
                return

            now = time.time()
            if position > 0:
                self._last_position = position
            if previous_position is not None:
                delta = position - previous_position
                elapsed = now - previous_clock
                # Normal playback advances about as fast as the clock; jumps
                # (seeks) and pauses don't count as watching
                if 0 < delta <= elapsed * 2 + 1:
                    self._watch_time += delta
                    since_report += delta
            previous_position, previous_clock = position, now

            if since_report >= _REPORT_EVERY:
                since_report = 0.0
                self._send_progress(position)

            if self.monitor.waitForAbort(1):
                return

        log("Progress monitoring loop ended", xbmc.LOGINFO)
