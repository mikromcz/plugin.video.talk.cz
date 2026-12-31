"""
Local HTTP proxy between inputstream.adaptive and Bunny Stream's CDN.

Bunny's CDN now and then answers a single HLS segment (or a whole variant
playlist) with 502 for a while; a few minutes later the same file loads fine.
The site's player (hls.js) rides that out: it retries with growing delays and
switches to another quality. inputstream.adaptive retries six times within
about three seconds and then ends playback as if the video was over.

The proxy runs in the plugin process for as long as the video plays. It
forwards every request to the CDN, retries 5xx answers and network errors for
up to ~10 seconds, and when a segment still fails it serves the same segment
from another quality (Bunny cuts all qualities at the same points). For
adaptive playback it also leaves variants that don't work out of the master
playlist.

The signed CDN path (bcdn_token=.../<guid>/...) is kept as is behind
http://127.0.0.1:<port>, so the relative URIs inside the playlists resolve to
the proxy without rewriting.
"""

import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import requests
import xbmc

from .scraper import filter_hls_master
from .utils import log

# Waits between retries of a failed request, in seconds; together with the
# deadline this keeps the answer within Kodi's 20 s low-speed timeout
_RETRY_DELAYS = (0.5, 1, 2, 3, 4)
_RETRY_DEADLINE = 10
_REQUEST_TIMEOUT = 8
_FALLBACK_TIMEOUT = 4
_FALLBACK_QUALITIES = 2

# Stop the proxy this long after playback ended, or when it never started
_STOP_AFTER_IDLE = 5
_START_TIMEOUT = 60

_SEGMENT_RE = re.compile(r'/(\d+)p/([^/?]+\.ts)$')


def cdn_session():
    """
    requests.Session for the CDN and the player page. It ignores the
    environment: .netrc (requests before 2.32.4 can leak its passwords to
    a crafted URL, CVE-2024-47081) and proxy variables.
    """
    session = requests.Session()
    session.trust_env = False
    return session


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, format, *args):
        """Keep the default stderr access log out of Kodi's log"""

    def do_GET(self):
        proxy = self.server.proxy
        path = self.path
        if not proxy.allows(path):
            self.send_error(403)
            return
        headers = {}
        if 'Range' in self.headers:
            headers['Range'] = self.headers['Range']

        response = proxy.fetch(path, headers)
        if response is None or response.status_code >= 500:
            response = proxy.fallback_segment(path, headers) or response

        if response is None:
            self.send_error(502)
            return

        body = response.content
        if response.status_code == 200 and urlsplit(path).path.endswith('.m3u8'):
            body = proxy.rewrite_playlist(path, response.text).encode('utf-8')

        try:
            self.send_response(response.status_code)
            self.send_header('Content-Type', response.headers.get('Content-Type', 'application/octet-stream'))
            if 'Content-Range' in response.headers:
                self.send_header('Content-Range', response.headers['Content-Range'])
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # The player dropped the request (seek, stop)
            pass


class HlsProxy:
    """
    One proxy per played video.

    Args:
        origin (str): CDN origin, e.g. 'https://vz-b7aa7676-501.b-cdn.net'
        heights (list): Working qualities, highest first, for segment fallback
        broken (list): Qualities to leave out of the master playlist
        directory (str): Signed path of the video's directory (ends with '/'),
            the only one that is served
    """

    def __init__(self, origin, heights, broken, directory):
        self.origin = origin
        self.directory = unquote(directory)
        self.heights = list(heights)
        self.broken = list(broken)
        self._local = threading.local()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        self.server.daemon_threads = True
        self.server.proxy = self
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'

    def allows(self, path):
        """
        True for a path inside the video's directory. Without the leading '/'
        the path would extend the origin into another host ('@example.com/').
        Compared decoded, the player may encode the path differently.
        """
        decoded = unquote(urlsplit(path).path)
        return (path.startswith('/') and decoded.startswith(self.directory)
                and '..' not in decoded.split('/'))

    def _session(self):
        """requests.Session per handler thread (keep-alive to the CDN)"""
        session = getattr(self._local, 'session', None)
        if session is None:
            session = self._local.session = cdn_session()
        return session

    def fetch(self, path, headers):
        """
        GET a CDN path, retrying 5xx answers and network errors.

        Returns:
            requests.Response: The last answer (may still be 5xx), or None
            when the CDN couldn't be reached at all
        """
        url = self.origin + path
        deadline = time.monotonic() + _RETRY_DEADLINE
        delays = iter(_RETRY_DELAYS)
        attempt = 0
        while True:
            attempt += 1
            response = None
            timeout = max(1.0, min(_REQUEST_TIMEOUT, deadline - time.monotonic()))
            try:
                response = self._session().get(url, headers=headers, timeout=timeout)
                if response.status_code < 500:
                    if attempt > 1:
                        log(f"{_short(path)} loaded on attempt {attempt}", xbmc.LOGINFO)
                    return response
                problem = f'HTTP {response.status_code}'
            except requests.exceptions.RequestException as e:
                problem = type(e).__name__

            delay = next(delays, None)
            if delay is None or time.monotonic() + delay >= deadline:
                log(f"{_short(path)} failed {attempt}x ({problem}), giving up", xbmc.LOGWARNING)
                return response
            log(f"{_short(path)} failed ({problem}), retrying in {delay}s", xbmc.LOGINFO)
            time.sleep(delay)

    def fallback_segment(self, path, headers):
        """
        The same segment from another quality, nearest lower one first.

        Returns:
            requests.Response or None
        """
        match = _SEGMENT_RE.search(urlsplit(path).path)
        if not match:
            return None
        height = int(match.group(1))
        others = sorted((h for h in self.heights if h != height),
                        key=lambda h: (h > height, abs(h - height)))
        for other in others[:_FALLBACK_QUALITIES]:
            alt_path = path.replace(f'/{height}p/{match.group(2)}', f'/{other}p/{match.group(2)}')
            try:
                response = self._session().get(self.origin + alt_path, headers=headers,
                                               timeout=_FALLBACK_TIMEOUT)
            except requests.exceptions.RequestException:
                continue
            if response.status_code < 400:
                log(f"{_short(path)} served from {other}p instead", xbmc.LOGWARNING)
                return response
        return None

    def rewrite_playlist(self, path, text):
        """Point absolute CDN URLs at the proxy; drop broken master variants"""
        text = text.replace(self.origin, self.base)
        if urlsplit(path).path.endswith('/playlist.m3u8') and self.broken:
            text = filter_hls_master(text, self.broken)
        return text

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()
        log(f"HLS proxy listening on {self.base}", xbmc.LOGINFO)

    def _watch(self):
        """Shut the proxy down once its video no longer plays"""
        player = xbmc.Player()
        monitor = xbmc.Monitor()
        started = False
        waited = 0
        idle = 0
        while not monitor.waitForAbort(1):
            if player.isPlaying():
                started = True
                idle = 0
                try:
                    playing = player.getPlayingFile()
                except RuntimeError:
                    playing = ''
                # Another stream took over (a plugin:// path says nothing)
                if playing.startswith('http') and not playing.startswith(self.base):
                    break
            elif started:
                idle += 1
                if idle >= _STOP_AFTER_IDLE:
                    break
            else:
                waited += 1
                if waited >= _START_TIMEOUT:
                    break
        self.server.shutdown()
        self.server.server_close()
        log(f"HLS proxy on {self.base} stopped", xbmc.LOGINFO)


def _short(path):
    """Log-friendly path: drop the token part, keep '<guid>/1080p/video12.ts'"""
    return '/'.join(urlsplit(path).path.split('/')[-3:])


def start_proxy(url, heights, broken):
    """
    Serve an HLS stream through a local proxy.

    Args:
        url (str): Signed CDN URL of the master or a variant playlist
        heights (list): Working qualities
        broken (list): Qualities to leave out of the master playlist

    Returns:
        str: The same stream through the proxy, or the CDN URL itself if the
        proxy can't be started
    """
    parts = urlsplit(url)
    origin = f'{parts.scheme}://{parts.netloc}'
    # '/<token>/<guid>/playlist.m3u8' or '/<token>/<guid>/720p/video.m3u8'
    directory = re.sub(r'(?:\d+p/)?[^/]+$', '', parts.path)
    try:
        proxy = HlsProxy(origin, heights, broken, directory)
        proxy.start()
    except OSError as e:
        log(f"HLS proxy failed to start, playing directly: {str(e)}", xbmc.LOGWARNING)
        return url
    return proxy.base + url[len(origin):]
