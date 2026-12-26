import threading
import xbmc
import xbmcgui
from .auth import get_session, fetch_page
from .constants import _ADDON
from .scraper import parse_news
from .standanews import format_news_label
from .utils import log

class NewsMonitor:
    """
    Background monitor for STANDANEWS updates that keeps session alive
    and notifies user of new content
    """

    def __init__(self):
        self.running = False
        self.thread = None
        self.kodi_monitor = xbmc.Monitor()
        self.pending_notifications = []

    def _should_stop(self):
        """Check if the monitor should stop (Kodi exit or manual stop)"""
        return not self.running or self.kodi_monitor.abortRequested()

    def start(self):
        """Start the background monitoring"""
        if self.running:
            return

        self.running = True
        self.thread = threading.Thread(target=self._monitor_loop)
        self.thread.daemon = True
        self.thread.start()
        log("STANDANEWS monitor started", xbmc.LOGINFO)

    def _monitor_loop(self):
        """Main monitoring loop"""
        while not self._should_stop():
            try:
                # Check if monitoring is still enabled
                if not _ADDON.getSettingBool('monitor_talknews'):
                    log("STANDANEWS monitoring disabled, stopping", xbmc.LOGINFO)
                    break

                # Get check interval in hours from the 'check_interval' enum
                interval_index = int(_ADDON.getSetting('check_interval'))
                if 0 <= interval_index < len(_INTERVAL_OPTIONS):
                    interval_hours = _INTERVAL_OPTIONS[interval_index]
                else:
                    interval_hours = _DEFAULT_INTERVAL_HOURS

                log(f"Checking STANDANEWS (interval: {interval_hours}h)", xbmc.LOGDEBUG)

                # Check for new items
                self._check_news()

                # Check for pending notifications to show
                self._check_and_show_pending()

                # Wait for the specified interval using Kodi's waitForAbort
                # which returns True immediately when Kodi is shutting down
                interval_seconds = interval_hours * 3600
                for _ in range(interval_seconds // 300):  # 5-minute intervals
                    if self._should_stop():
                        break
                    if self.kodi_monitor.waitForAbort(300):
                        break  # Kodi is shutting down

                    # Check for pending notifications during wait periods too
                    self._check_and_show_pending()

            except Exception as e:
                log(f"Error in STANDANEWS monitor loop: {str(e)}", xbmc.LOGERROR)
                # Wait a bit before retrying, but respect Kodi shutdown
                if self.kodi_monitor.waitForAbort(60):
                    break

        self.running = False
        _KODI_WINDOW.clearProperty(_MONITOR_PROP)

    def _check_news(self):
        """
        Check the STANDANEWS page for a new post

        Returns:
            bool: True if a new item was found (and announced), False if not,
            None if the check itself failed.
        """
        try:
            # Get a session (this keeps the cookie alive)
            session = get_session()
            if not session:
                log("Could not get session for STANDANEWS check", xbmc.LOGWARNING)
                return None

            html = fetch_page(session, '/standanews')
            if html is None:
                return None

            log("Successfully fetched STANDANEWS page, session is alive", xbmc.LOGDEBUG)

            # The first item is the most recent one
            news_items = parse_news(html)
            if not news_items:
                log("No STANDANEWS items found", xbmc.LOGDEBUG)
                return False

            # Re-read the last seen title from settings on every check rather
            # than holding it for the lifetime of the thread: a manual check
            # (check_news_now) runs in a different Python context and can
            # only share state with this thread through the setting.
            last_seen_title = _ADDON.getSetting(_LAST_SEEN_SETTING)

            first = news_items[0]
            current_title = format_news_label(first['tag'], first['title'])
            log(f"Current STANDANEWS title: {current_title[:50]}...", xbmc.LOGDEBUG)

            # Initialize the last seen title if not set yet
            if not last_seen_title:
                _ADDON.setSetting(_LAST_SEEN_SETTING, current_title)
                log("Initialized last seen STANDANEWS title", xbmc.LOGINFO)
                return False

            # Check if this is a new item
            if current_title != last_seen_title:
                log(f"New STANDANEWS item detected: {current_title}", xbmc.LOGINFO)

                # Update last seen title BEFORE showing notification to prevent
                # duplicate dialogs if multiple monitor instances are running
                _ADDON.setSetting(_LAST_SEEN_SETTING, current_title)

                self._show_notification(first['tag'], first['title'], first['text'])
                return True

            return False

        except Exception as e:
            log(f"Error checking STANDANEWS: {str(e)}", xbmc.LOGERROR)
            return None

    def _show_notification(self, show_name, title_text, meta_text=""):
        """Show notification for new STANDANEWS item

        Args:
            show_name (str): Post tag (e.g. "PŘIPRAVUJEME", "ZPRÁVA")
            title_text (str): Post title
            meta_text (str): Post teaser text
        """
        try:
            if self._should_stop():
                return

            # Toast notification uses just the show name + title; the ok() dialog
            # (shown immediately, or later from the pending queue) also gets meta_text
            toast_content = f"[COLOR limegreen]{show_name.upper()}[/COLOR]\n{title_text}" if show_name else title_text
            ok_content = f"{toast_content}\n{meta_text}" if meta_text else toast_content

            # Check if video is playing
            player = xbmc.Player()
            if player.isPlayingVideo():
                # Show non-intrusive toast notification during playback
                icon = _ADDON.getAddonInfo('icon')
                xbmcgui.Dialog().notification('STANDANEWS', toast_content, icon, time=8000)

                # Store full content for later display when playback stops
                self.pending_notifications.append(ok_content)
            else:
                # Show modal dialog when not playing video
                xbmcgui.Dialog().ok('STANDANEWS', ok_content)

        except Exception as e:
            log(f"Error showing STANDANEWS notification: {str(e)}", xbmc.LOGERROR)

    def _check_and_show_pending(self):
        """Check if playback stopped and show any pending notifications"""
        try:
            if self._should_stop():
                return

            player = xbmc.Player()
            if not player.isPlayingVideo() and self.pending_notifications:
                # Show all pending notifications
                for content in self.pending_notifications:
                    if self._should_stop():
                        break
                    xbmcgui.Dialog().ok('STANDANEWS', content)

                # Clear pending notifications
                count = len(self.pending_notifications)
                self.pending_notifications.clear()
                log(f"Showed {count} pending STANDANEWS notifications", xbmc.LOGINFO)

        except Exception as e:
            log(f"Error showing STANDANEWS notification: {str(e)}", xbmc.LOGERROR)

# Setting holding the label of the newest post already announced
_LAST_SEEN_SETTING = 'last_standanews_title'

# Check interval in hours per 'check_interval' setting index
_INTERVAL_OPTIONS = [1, 3, 6, 12, 24, 48]
_DEFAULT_INTERVAL_HOURS = 6

# Global monitor instance
_monitor = None
_monitor_lock = threading.Lock()

# Cross-invocation singleton guard.
# xbmcgui.Window(10000) is the Kodi Home screen — its properties live in
# Kodi's own memory and survive Python context restarts (reuselanguageinvoker=false).
_KODI_WINDOW = xbmcgui.Window(10000)
_MONITOR_PROP = 'plugin.video.talk.cz.monitor_running'

def start_monitor():
    """Start the STANDANEWS monitor if enabled"""
    global _monitor

    if not _ADDON.getSettingBool('monitor_talknews'):
        return

    with _monitor_lock:
        # Primary guard: window property persists across plugin Python contexts
        if _KODI_WINDOW.getProperty(_MONITOR_PROP) == 'true':
            return
        # Secondary guard: in-process check (reuselanguageinvoker=true or same context)
        if _monitor and _monitor.running:
            return

        _KODI_WINDOW.setProperty(_MONITOR_PROP, 'true')
        _monitor = NewsMonitor()
        _monitor.start()

def check_news_now():
    """
    Run a single STANDANEWS check right away (context menu "Zkontrolovat STANDANEWS").

    Uses a throwaway NewsMonitor in this Python context; the background
    thread (if any) is unaffected. Both share the last-seen title
    setting, so an item announced here won't be announced again by the thread.
    """

    monitor = NewsMonitor()
    # _show_notification() bails out when the monitor isn't running
    monitor.running = True
    try:
        result = monitor._check_news()
    finally:
        monitor.running = False

    icon = _ADDON.getAddonInfo('icon')
    if result is None:
        xbmcgui.Dialog().notification('STANDANEWS', 'Kontrola novinek se nezdařila', xbmcgui.NOTIFICATION_ERROR)
    elif result:
        # Reload the listing so the new item shows up
        xbmc.executebuiltin('Container.Refresh')
    else:
        xbmcgui.Dialog().notification('STANDANEWS', 'Žádné nové novinky', icon, time=3000)