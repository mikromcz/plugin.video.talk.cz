import os
import http.server
import socket
import socketserver
import json
import requests
import threading
import xbmc
import xbmcgui
from urllib.parse import urlparse
from .auth import LOGIN_CHECK_MARKER, LOGIN_CHECK_URL
from .constants import _ADDON
from .utils import log


class ConfigHandler(http.server.BaseHTTPRequestHandler):
    """
    Custom handler for the config server

    GET /talk - Serve the HTML template
    POST /talk/save - Save the session cookie
    POST /talk/test - Test the session cookie

    Deliberately based on BaseHTTPRequestHandler, not SimpleHTTPRequestHandler:
    the latter's inherited do_HEAD would serve file metadata (existence, size,
    modification time) for anything under Kodi's working directory. Methods
    not defined here get a 501.
    """

    def log_message(self, format, *args):
        """Send the per-request access log to the Kodi log instead of stderr."""
        log(f"{self.address_string()} {format % args}", xbmc.LOGDEBUG)

    def _send_json(self, payload):
        """Write a JSON body with a 200 response."""
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode('utf-8'))

    # Handle GET requests
    def do_GET(self):
        parsed_path = urlparse(self.path)
        if parsed_path.path == '/talk':
            # Read the template before committing to a status line, so a failure
            # can still be answered with a clean 500 instead of a broken 200
            html_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'webconfig.html')
            try:
                with open(html_path, 'r', encoding='utf-8') as f:
                    html_content = f.read()
            except (OSError, UnicodeDecodeError) as e:
                log(f'Error reading HTML template: {str(e)}', xbmc.LOGERROR)
                self.send_error(500, 'Error reading template')
                return

            # Replace placeholder with current cookie
            html_content = html_content.replace('{{CURRENT_COOKIE}}', _ADDON.getSetting('session_cookie'))

            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(html_content.encode('utf-8'))
            return

        self.send_error(404)

    def _read_cookie(self):
        """
        Read the 'cookie' field from a JSON request body.

        Returns the stripped cookie string, or None after sending a 400.
        Stripping matters: values copied from DevTools often carry a trailing
        space or newline, which the server would treat as a different session.
        """
        try:
            content_length = int(self.headers.get('Content-Length', 0))
            data = json.loads(self.rfile.read(content_length))
            cookie = data['cookie']
            if not isinstance(cookie, str):
                raise TypeError('cookie is not a string')
        except (TypeError, ValueError, KeyError) as e:
            log(f'Invalid {self.path} request: {str(e)}', xbmc.LOGWARNING)
            self.send_error(400, "Invalid request body or missing 'cookie' field")
            return None
        return cookie.strip()

    # Handle POST requests
    def do_POST(self):
        parsed_path = urlparse(self.path)

        if parsed_path.path == '/talk/save':
            log('Path matched /talk/save, processing request', xbmc.LOGINFO)

            cookie = self._read_cookie()
            if cookie is None:
                return

            _ADDON.setSetting('session_cookie', cookie)

            self._send_json({'status': 'success'})
            return

        elif parsed_path.path == '/talk/test':
            log('Path matched /talk/test, processing request', xbmc.LOGINFO)

            # Test the value from the page, not the saved setting: reading the
            # setting back is unreliable while Kodi's settings dialog is open,
            # and this way the test also works before saving
            session_cookie = self._read_cookie()
            if session_cookie is None:
                return

            success = False
            message = 'Cookie není platné nebo je expirované'

            try:
                with requests.Session() as session:
                    session.cookies.set('PHPSESSID', session_cookie, domain='www.talktv.cz')
                    response = session.get(LOGIN_CHECK_URL, timeout=10)

                if LOGIN_CHECK_MARKER in response.text:
                    success = True
                    message = 'Cookie je platné!'

                self._send_json({'success': success, 'message': message})
                return

            except Exception as e:
                self._send_json({'success': False,
                                 'message': f'Chyba při testování: {str(e)}'})
                return
        else:
            log(f'No matching handler for path: {parsed_path}', xbmc.LOGINFO)
            self.send_error(404)

# Global server control
_server_shutdown_event = threading.Event()
_server_instance = None

# Window(10000) property survives across plugin invocations (each runs in its
# own Python context), so it is the only way to tell whether another invocation
# already owns the server. Without it a second invocation would bind the same
# port again - which SO_REUSEADDR permits on Windows.
_KODI_WINDOW = xbmcgui.Window(10000)
_SERVER_PROP = 'plugin.video.talk.cz.webconfig_running'


def start_server_thread(force=False):
    """
    Start the config server in a background thread.

    Args:
        force (bool): Skip the enable_config_page check. Used by the "show IP"
            settings button: while the settings dialog is open, the toggle the
            user just switched on is not saved yet, so a fresh invocation still
            reads it as False.
    """
    server_thread = threading.Thread(target=start_server, args=(force,))
    server_thread.daemon = True
    server_thread.start()


def start_server(force=False):
    """
    Start the config server with auto-shutdown after 10 minutes

    If the config page is enabled (or force is set), start the server at the
    specified port and automatically shut it down after 10 minutes while
    disabling the setting
    """
    global _server_instance

    if not force and not _ADDON.getSettingBool('enable_config_page'):
        return

    if _KODI_WINDOW.getProperty(_SERVER_PROP) == 'true':
        log('Config server already running in another invocation', xbmc.LOGDEBUG)
        return

    port = int(_ADDON.getSetting('config_port'))
    _KODI_WINDOW.setProperty(_SERVER_PROP, 'true')

    try:
        # Create custom TCPServer class with better socket options
        class ReuseAddrTCPServer(socketserver.TCPServer):
            allow_reuse_address = True

            def server_bind(self):
                # Set SO_REUSEADDR before binding
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                # On Linux, also set SO_REUSEPORT if available
                try:
                    self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except (OSError, AttributeError):
                    pass  # SO_REUSEPORT not available on all systems
                super().server_bind()

        _server_instance = ReuseAddrTCPServer(("", port), ConfigHandler)

        # handle_request() blocks until a request arrives unless a timeout is
        # set, and it never calls service_actions(). Without this the loop below
        # cannot notice the auto-shutdown event and the port stays bound (and
        # /talk/save stays reachable) until someone makes one more request.
        _server_instance.timeout = 1

        # Start auto-shutdown timer (10 minutes)
        shutdown_timer = threading.Timer(600.0, _auto_shutdown_server)
        shutdown_timer.daemon = True
        shutdown_timer.start()

        log(f'Config server started at port {port} (auto-shutdown in 10 minutes)', xbmc.LOGINFO)

        # Serve until shutdown is requested or Kodi exits
        monitor = xbmc.Monitor()
        while not _server_shutdown_event.is_set() and not monitor.abortRequested():
            _server_instance.handle_request()

    except Exception as e:
        log(f'Config server error: {str(e)}', xbmc.LOGERROR)
    finally:
        _cleanup_server()

def _auto_shutdown_server():
    """Auto-shutdown the server after timeout and disable the setting"""
    try:
        log('Config server auto-shutdown triggered (10 minutes timeout)', xbmc.LOGINFO)

        # Signal server to shutdown
        _server_shutdown_event.set()

        # Disable the config page setting
        _ADDON.setSettingBool('enable_config_page', False)

        # Show notification to user
        xbmcgui.Dialog().notification(
            'Konfigurační server',
            'Server byl automaticky vypnut po 10 minutách',
            _ADDON.getAddonInfo('icon'),
            time=5000
        )

    except Exception as e:
        log(f'Error during auto-shutdown: {str(e)}', xbmc.LOGERROR)

def _cleanup_server():
    """Clean up server resources"""
    global _server_instance

    try:
        if _server_instance:
            _server_instance.server_close()
            _server_instance = None
        _server_shutdown_event.clear()
        _KODI_WINDOW.clearProperty(_SERVER_PROP)
        log('Config server cleaned up', xbmc.LOGDEBUG)
    except Exception as e:
        log(f'Error cleaning up server: {str(e)}', xbmc.LOGERROR)
