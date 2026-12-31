import time
import requests
import xbmc
import xbmcgui
from .constants import _ADDON, BASE_URL, SITE_DOMAIN
from .scraper import is_logged_in
from .utils import log

# The page used to verify a cookie: the homepage is rendered with a logout link
# only for a logged-in user (see scraper.is_logged_in)
_LOGIN_CHECK_URL = BASE_URL + '/'

# Headers for Nette/Naja AJAX requests (load-more signals, progress reports)
AJAX_HEADERS = {
    'Accept': 'application/json',
    'X-Requested-With': 'XMLHttpRequest',
    'Referer': BASE_URL + '/'
}

_USER_AGENT = 'Mozilla/5.0 (Kodi; plugin.video.talk.cz)'

# Session caching
_session_cache = {
    'session': None,
    'cookie': None,  # The cookie 'session' was validated with
    'validated_at': 0,
    'ttl': 3600,  # 1 hour cache
    'failed_cookie': None,  # Track failed cookies to show error each time
    'network_error': False  # Track if last failure was network-related (not cookie)
}

def new_session(session_cookie):
    """
    Create a requests session carrying the site cookies.

    Besides PHPSESSID it sets Nette's '_nss' same-site cookie: without it the
    site ignores signals (?do=loadMore, ?do=progress) and answers with a
    redirect instead.

    Args:
        session_cookie (str): PHPSESSID value

    Returns:
        requests.Session
    """

    session = requests.Session()
    session.headers['User-Agent'] = _USER_AGENT
    session.cookies.set('PHPSESSID', session_cookie, domain=SITE_DOMAIN, secure=True)
    session.cookies.set('_nss', '1', domain=SITE_DOMAIN)
    return session

def cookie_is_valid(session_cookie):
    """
    Check a cookie with a fresh, uncached session. Used by the "test cookie"
    button and the web config page, right after the user pasted a new value.

    Returns:
        bool: True when the site shows that cookie as logged in

    Raises:
        requests.exceptions.RequestException: The site couldn't be reached
    """

    with new_session(session_cookie) as session:
        return is_logged_in(session.get(_LOGIN_CHECK_URL, timeout=10).text)

def remember_rotated_cookie(session, html):
    """
    Save a PHPSESSID the server handed out in place of the configured one.

    If the site rotates the session ID, the requests session picks the new
    value up from Set-Cookie, but the setting would keep the old one - and
    after a Kodi restart the old ID is no longer valid. Only a page rendered
    for a logged-in user is trusted, so an anonymous session that replaces an
    expired login never overwrites the user's cookie.

    Args:
        session (requests.Session): Session the page was fetched with
        html (str): The fetched page
    """

    configured = _ADDON.getSetting('session_cookie')
    values = [c.value for c in session.cookies if c.name == 'PHPSESSID']
    rotated = [v for v in values if v and v != configured]
    if not rotated or not is_logged_in(html):
        return

    new_value = rotated[-1]
    # Keep exactly one PHPSESSID in the jar so requests can't send a stale one
    for cookie in [c for c in session.cookies if c.name == 'PHPSESSID']:
        session.cookies.clear(cookie.domain, cookie.path, cookie.name)
    session.cookies.set('PHPSESSID', new_value, domain=SITE_DOMAIN, secure=True)

    _ADDON.setSetting('session_cookie', new_value)
    if _session_cache['session'] is session:
        _session_cache['cookie'] = new_value
    log("Server issued a new PHPSESSID, saved it to settings", xbmc.LOGINFO)

def get_session():
    """
    Get a requests session with authentication cookie.
    Uses caching to avoid repeated validation requests.

    Returns:
        requests.Session: A session object with authentication cookie set
        None: Authentication failed (invalid cookie or network error)
    """
    current_time = time.time()
    session_cookie = _ADDON.getSetting('session_cookie')

    # Check if this is the same cookie that failed before
    if (session_cookie and session_cookie == _session_cache['failed_cookie']):
        log("Using previously failed cookie", xbmc.LOGDEBUG)
        return None

    # Check if we have a valid cached session for this exact cookie. Comparing
    # the cookie matters because the user can change it mid-session (settings or
    # the web config page) while a long-lived context - the STANDANEWS monitor -
    # still holds a session validated with the previous one.
    if (_session_cache['session'] and
        session_cookie and
        _session_cache['cookie'] == session_cookie and
        _session_cache['validated_at'] > 0 and
        current_time - _session_cache['validated_at'] < _session_cache['ttl']):
        log("Using cached session", xbmc.LOGDEBUG)
        return _session_cache['session']

    if not session_cookie:
        log("No session cookie configured", xbmc.LOGWARNING)
        return None

    session = new_session(session_cookie)

    # Retry once on network error (transient failures)
    for attempt in range(2):
        try:
            response = session.get(_LOGIN_CHECK_URL, timeout=10)

            if is_logged_in(response.text):
                log("Session cookie valid", xbmc.LOGINFO)
                _session_cache.update({'session': session, 'cookie': session_cookie,
                                       'validated_at': current_time,
                                       'failed_cookie': None, 'network_error': False})
                remember_rotated_cookie(session, response.text)
                return session

            # Session invalid - mark cookie as failed
            log("Session cookie invalid", xbmc.LOGWARNING)
            _session_cache.update({'session': None, 'cookie': None, 'validated_at': 0,
                                   'failed_cookie': session_cookie, 'network_error': False})
            return None

        except requests.exceptions.ConnectionError as e:
            if attempt == 0:
                # waitForAbort instead of sleep so a Kodi shutdown isn't held up
                log(f"Network error, retrying in 2s: {str(e)}", xbmc.LOGWARNING)
                xbmc.Monitor().waitForAbort(2)
                continue
            log(f"Session validation failed (network error): {str(e)}", xbmc.LOGERROR)
            _session_cache.update({'session': None, 'cookie': None, 'validated_at': 0,
                                   'network_error': True})
            return None

        except Exception as e:
            log(f"Session validation failed: {str(e)}", xbmc.LOGERROR)
            _session_cache.update({'session': None, 'cookie': None, 'validated_at': 0,
                                   'failed_cookie': session_cookie, 'network_error': False})
            return None

def require_session():
    """
    Get session, showing auth error dialog if failed.

    Returns:
        requests.Session: A valid session object
        None: Authentication failed (error dialog already shown)
    """
    session = get_session()
    if not session:
        log("Failed to get valid session", xbmc.LOGERROR)
        if is_cookie_failed():
            xbmcgui.Dialog().ok('Chyba autentizace', 'Neplatná nebo prošlá session cookie.\n\nProsím aktualizujte cookie v nastavení doplňku.')
        elif _session_cache.get('network_error'):
            xbmcgui.Dialog().notification('Chyba sítě', 'Nelze se připojit k STANDASHOW.cz', xbmcgui.NOTIFICATION_ERROR, time=5000)
        elif not _ADDON.getSetting('session_cookie'):
            xbmcgui.Dialog().ok('Chyba autentizace', 'Není nastavena session cookie.\n\nZadejte ji v nastavení doplňku.')
        return None
    return session

def is_cookie_failed():
    """
    Check if the current session cookie is the one that previously failed

    Returns:
        bool: True if current cookie is marked as failed
    """
    session_cookie = _ADDON.getSetting('session_cookie')
    return bool(session_cookie) and session_cookie == _session_cache.get('failed_cookie')

def _site_url(path):
    """Absolute URL of a site path ('/videa'); absolute URLs pass through."""
    return path if path.startswith('http') else BASE_URL + path

def fetch_page(session, path):
    """
    GET a site page.

    Args:
        session (requests.Session): Authenticated session
        path (str): Site path ('/videa') or absolute URL

    Returns:
        str: Page HTML, or None on an HTTP error (already logged)
    """

    url = _site_url(path)
    response = session.get(url, timeout=10)
    if response.status_code != 200:
        log(f"Failed to fetch {url}: {response.status_code}", xbmc.LOGERROR)
        return None
    remember_rotated_cookie(session, response.text)
    return response.text

def fetch_ajax(session, path):
    """
    GET a Nette signal the way the site's own JS (Naja) does, e.g. the
    '/videa?page=2&do=loadMore' pagination.

    Returns:
        dict: Decoded JSON response, or None on error (already logged)
    """

    url = _site_url(path)
    response = session.get(url, headers=AJAX_HEADERS, timeout=10)
    if response.status_code != 200:
        log(f"AJAX request failed {url}: {response.status_code}", xbmc.LOGERROR)
        return None
    try:
        return response.json()
    except ValueError:
        log(f"AJAX response is not JSON: {url}", xbmc.LOGERROR)
        return None

def test_session():
    """
    Test if the current session cookie is valid.

    Deliberately bypasses get_session()'s cache (see cookie_is_valid): this
    runs right after the user pastes a new cookie, when a cached "valid"
    verdict for the old one would be misleading.
    """

    # Get the session cookie
    session_cookie = _ADDON.getSetting('session_cookie')
    log("Testing session cookie", xbmc.LOGINFO)

    if not session_cookie:
        # Inform user they need to save settings first if no cookie is found
        dialog_result = xbmcgui.Dialog().yesno(
            'Ověření cookie',
            'Není nastaveno žádné session cookie. Zadejte ho v nastavení doplňku a nastavení uložte.\n\nChcete nyní otevřít nastavení?'
        )
        if dialog_result:
            _ADDON.openSettings()
        return False

    try:
        if cookie_is_valid(session_cookie):
            log("Session cookie is valid", xbmc.LOGINFO)
            xbmcgui.Dialog().ok('Ověření cookie', 'Cookie je platné, jste přihlášeni.')
            return True
        else:
            log("Session cookie is invalid", xbmc.LOGERROR)
            xbmcgui.Dialog().ok('Ověření cookie', 'Cookie není platné nebo je expirované.\n\nPokud jste právě zadali nové cookie, nejdřív nastavení ULOŽTE a teprve potom spusťte test.\n\nJinak si z prohlížeče zkopírujte nové cookie.')
            return False

    except Exception as e:
        log(f"Session test failed: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().ok('Ověření cookie', 'Cookie se nepodařilo ověřit. Zkontrolujte připojení k internetu a zkuste to znovu.')
        return False
