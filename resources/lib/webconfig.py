import html
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import xbmc
import xbmcaddon
import xbmcgui
from .auth import cookie_is_valid
from .constants import _ADDON, ADDON_ID
from .utils import log

# The server stops by itself after this many seconds
_LIFETIME = 600

# Stop once the config page has been off for this many seconds. Not at once:
# Kodi saves the settings only after their dialog has closed
_OFF_DELAY = 2

# Longest accepted request body; a PHPSESSID is a few dozen characters
_MAX_BODY = 4096

# Characters PHP uses in session IDs
_COOKIE_RE = re.compile(r'[A-Za-z0-9,-]{1,256}')

# Access code alphabet, without characters that look alike on a TV (0/O, 1/I/L)
_CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
_CODE_LENGTH = 8

# Shown instead of the config page until the right code is given
_CODE_PAGE = '''<!DOCTYPE html>
<html lang="cs">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>STANDASHOW.cz</title></head>
<body style="background:#0f0f0f;color:white;font-family:Arial,sans-serif;text-align:center;padding:20px">
<h2>Zadejte přístupový kód</h2>
<p>Kód zobrazí Kodi: nastavení doplňku → Zjistit adresu konfigurační stránky.</p>
<form method="get" action="/talk">
<input name="code" autocomplete="off" autofocus style="padding:8px;text-transform:uppercase">
<button style="padding:8px 16px">Pokračovat</button>
</form>
</body>
</html>'''


class ConfigHandler(BaseHTTPRequestHandler):
    """
    Custom handler for the config server

    GET /talk?code=... - Serve the HTML template (a code form without the code)
    POST /talk/save - Save the session cookie
    POST /talk/test - Test the session cookie

    The page is reachable by anyone on the network, so every request needs the
    one-time access code shown in Kodi (POSTs in the X-Config-Code header), and
    the saved cookie is never sent out.

    Deliberately based on BaseHTTPRequestHandler, not SimpleHTTPRequestHandler:
    the latter's inherited do_HEAD would serve file metadata (existence, size,
    modification time) for anything under Kodi's working directory. Methods
    not defined here get a 501.
    """

    # Drop connections that send nothing (seconds)
    timeout = 5

    def log_message(self, format, *args):
        """Access log to the Kodi log, without the query (it holds the code)."""
        message = re.sub(r'\?\S*', '', format % args)
        log(f"{self.address_string()} {message}", xbmc.LOGDEBUG)

    def _send(self, status, content_type, body):
        """Write a complete response."""
        data = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', f'{content_type}; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        # The page URL holds the access code, keep it from other sites
        self.send_header('Referrer-Policy', 'same-origin')
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, payload):
        """Write a JSON body with a 200 response."""
        self._send(200, 'application/json', json.dumps(payload))

    def _host_allowed(self):
        """
        Accept only requests addressed to an IP address. A foreign website that
        points its own domain at this device (DNS rebinding) sends that domain.
        """
        try:
            ipaddress.ip_address(urlsplit(f"//{self.headers.get('Host', '')}").hostname or '')
            return True
        except ValueError:
            self.send_error(403, 'Open this page using the IP address')
            return False

    def _code_matches(self, code):
        """Compare a code from the request with the one shown in Kodi."""
        return secrets.compare_digest((code or '').strip().upper().encode('utf-8'),
                                      self.server.access_code.encode('utf-8'))

    # Handle GET requests
    def do_GET(self):
        if not self._host_allowed():
            return

        url = urlsplit(self.path)
        if url.path != '/talk':
            self.send_error(404)
            return

        if not self._code_matches(parse_qs(url.query).get('code', [''])[0]):
            self._send(403, 'text/html', _CODE_PAGE)
            return

        html_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'webconfig.html')
        try:
            with open(html_path, 'r', encoding='utf-8') as f:
                html_content = f.read()
        except (OSError, UnicodeDecodeError) as e:
            log(f'Error reading HTML template: {str(e)}', xbmc.LOGERROR)
            self.send_error(500, 'Error reading template')
            return

        status = 'Cookie je nastavena.' if _ADDON.getSetting('session_cookie') else 'Cookie zatím není nastavena.'
        self._send(200, 'text/html', html_content.replace('{{COOKIE_STATUS}}', html.escape(status, quote=True)))

    def _post_allowed(self):
        """
        Check where a POST comes from; sends the error response when refused.
        The JSON content type and the custom header can't be sent by a page
        from another origin without a CORS preflight, which gets a 501 here.
        """
        if not self._host_allowed():
            return False
        origin = self.headers.get('Origin')
        if origin is not None and origin != f"http://{self.headers['Host']}":
            self.send_error(403, 'Foreign origin')
            return False
        if not self._code_matches(self.headers.get('X-Config-Code')):
            self.send_error(403, 'Wrong access code')
            return False
        if self.headers.get_content_type() != 'application/json':
            self.send_error(415, 'Expected application/json')
            return False
        return True

    def _read_cookie(self):
        """
        Read the 'cookie' field from a JSON request body.

        Returns the stripped cookie string, or None after sending an error.
        Stripping matters: values copied from DevTools often carry a trailing
        space or newline, which the server would treat as a different session.
        """
        try:
            content_length = int(self.headers.get('Content-Length', 0))
            if not 0 < content_length <= _MAX_BODY:
                raise ValueError('bad content length')
            cookie = json.loads(self.rfile.read(content_length))['cookie']
            if not isinstance(cookie, str):
                raise TypeError('cookie is not a string')
        except (TypeError, ValueError, KeyError, OSError) as e:
            log(f'Invalid config page request: {type(e).__name__}', xbmc.LOGWARNING)
            self.send_error(400, "Invalid request body or missing 'cookie' field")
            return None

        cookie = cookie.strip()
        if not _COOKIE_RE.fullmatch(cookie):
            self._send_json({'success': False, 'message': 'Tohle není platná hodnota PHPSESSID'})
            return None
        return cookie

    # Handle POST requests
    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ('/talk/save', '/talk/test'):
            self.send_error(404)
            return
        if not self._post_allowed():
            return
        cookie = self._read_cookie()
        if cookie is None:
            return

        if path == '/talk/save':
            _ADDON.setSetting('session_cookie', cookie)
            log('Session cookie saved from the config page', xbmc.LOGINFO)
            try:
                self._send_json({'success': True, 'message': 'Cookie uloženo! Konfigurační stránka se vypnula, okno můžete zavřít.'})
            finally:
                # The job is done, don't stay reachable any longer
                self.server.cookie_saved.set()
            return

        # Test the value from the page, not the saved setting: reading the
        # setting back is unreliable while Kodi's settings dialog is open,
        # and this way the test also works before saving
        try:
            if cookie_is_valid(cookie):
                result = {'success': True, 'message': 'Cookie je platné!'}
            else:
                result = {'success': False, 'message': 'Cookie není platné nebo je expirované'}
        except Exception as e:
            log(f'Config page cookie test failed: {type(e).__name__}', xbmc.LOGWARNING)
            result = {'success': False, 'message': 'Cookie se nepodařilo ověřit, zkontrolujte připojení k internetu'}
        self._send_json(result)


class _ConfigServer(ThreadingHTTPServer):
    """
    Config server. Threaded, so that a connection that is slow or sends
    nothing can't hold up the others or the shutdown.
    """

    allow_reuse_address = True  # SO_REUSEADDR: rebind right after the previous run
    daemon_threads = True

    # handle_request() returns after this many seconds without a request, so
    # the serving loop can notice that it should stop
    timeout = 1

    def __init__(self, port):
        self.access_code = ''.join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
        self.cookie_saved = threading.Event()
        super().__init__(('', port), ConfigHandler)

    def server_bind(self):
        # On Linux, also set SO_REUSEPORT if available
        try:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except (OSError, AttributeError):
            pass  # SO_REUSEPORT not available on all systems
        super().server_bind()

    def handle_error(self, request, client_address):
        """Dropped connections are normal, keep tracebacks out of the log"""
        log(f'Config page connection from {client_address[0]} failed', xbmc.LOGDEBUG)

# Window(10000) property survives across plugin invocations (each runs in its
# own Python context), so it is the only way to tell whether another invocation
# already owns the server. Without it a second invocation would bind the same
# port again - which SO_REUSEADDR permits on Windows.
_KODI_WINDOW = xbmcgui.Window(10000)
_SERVER_PROP = 'plugin.video.talk.cz.webconfig_running'

# Access code of the running server, for the "show address" button, which may
# run in another invocation than the server
_CODE_PROP = 'plugin.video.talk.cz.webconfig_code'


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


def wait_for_access_code(seconds=5):
    """
    Access code of the running server, waiting for one that is just starting.

    Returns:
        str: The code, or '' when no server came up
    """
    monitor = xbmc.Monitor()
    deadline = time.monotonic() + seconds
    while True:
        code = _KODI_WINDOW.getProperty(_CODE_PROP)
        if code or time.monotonic() >= deadline or monitor.waitForAbort(0.1):
            return code


def _config_page_enabled():
    """Current state of the toggle; a fresh Addon object sees later changes."""
    return xbmcaddon.Addon(ADDON_ID).getSettingBool('enable_config_page')


def _config_page_wanted():
    """
    False when the toggle is saved as off. While the settings dialog is open,
    what the user sees there may not be saved yet, so that counts as wanted.
    """
    return _config_page_enabled() or xbmc.getCondVisibility('Window.IsVisible(addonsettings)')


def start_server(force=False):
    """
    Run the config server until a cookie is saved, the user turns the config
    page off, 10 minutes pass or Kodi exits.
    """
    if not force and not _config_page_enabled():
        return

    if _KODI_WINDOW.getProperty(_SERVER_PROP) == 'true':
        log('Config server already running in another invocation', xbmc.LOGDEBUG)
        return
    _KODI_WINDOW.setProperty(_SERVER_PROP, 'true')

    server = None
    notice = None
    try:
        port = int(_ADDON.getSetting('config_port'))
        server = _ConfigServer(port)
        _KODI_WINDOW.setProperty(_CODE_PROP, server.access_code)
        log(f'Config server started at port {port} (auto-shutdown in 10 minutes)', xbmc.LOGINFO)

        monitor = xbmc.Monitor()
        deadline = time.monotonic() + _LIFETIME
        off_since = None
        while not monitor.abortRequested():
            server.handle_request()

            if server.cookie_saved.is_set():
                notice = 'Cookie uložena, server byl vypnut'
                break
            if time.monotonic() >= deadline:
                notice = 'Server byl automaticky vypnut po 10 minutách'
                break
            if _config_page_wanted():
                off_since = None
            elif off_since is None:
                off_since = time.monotonic()
            elif time.monotonic() - off_since >= _OFF_DELAY:
                log('Config page turned off, stopping the server', xbmc.LOGINFO)
                break

    except Exception as e:
        log(f'Config server error: {str(e)}', xbmc.LOGERROR)
    finally:
        if server:
            server.server_close()
        _KODI_WINDOW.clearProperty(_CODE_PROP)
        _KODI_WINDOW.clearProperty(_SERVER_PROP)
        log('Config server stopped', xbmc.LOGINFO)

    if notice:
        _ADDON.setSettingBool('enable_config_page', False)
        xbmcgui.Dialog().notification('Konfigurační server', notice, _ADDON.getAddonInfo('icon'), time=5000)
