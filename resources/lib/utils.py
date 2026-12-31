import re
import sys
import traceback
from urllib.parse import urlencode
import xbmc
from .constants import _URL, _ADDON, ADDON_ID, PLAYLIST_EXTRAS

# Parts of URLs that give access to a video: Bunny's signed tokens and IDs of
# YouTube streams (the VIP stream is unlisted). People post their logs publicly.
_SECRETS_RE = re.compile(
    r'(token=|youtu\.be/|youtube\.com/(?:live|embed)/|youtube\.com/watch\?(?:[^\s\'"]*&)?v='
    r'|plugin\.video\.youtube/play/\?video_id=)[^&/?\s\'"<>)]+', re.IGNORECASE)

def mask_secrets(text):
    """Replace stream tokens and YouTube video IDs in a text with '***'."""

    return _SECRETS_RE.sub(r'\1***', text)

def log(msg, level=xbmc.LOGDEBUG):
    """
    Log message to Kodi log file with proper formatting and debug control.

    Args:
        msg (str): Message to log
        level (int): Log level (default: xbmc.LOGDEBUG)

    Example:
        log('This is a debug message', xbmc.LOGDEBUG)
        log('This is an error message', xbmc.LOGERROR)
    """

    if (level in [xbmc.LOGERROR, xbmc.LOGWARNING] or
        _ADDON.getSettingBool('debug')):

        # Get the caller's frame info
        frame = sys._getframe(1)
        function_name = frame.f_code.co_name

        # Format the message with function context
        formatted_msg = f"{ADDON_ID}: [{function_name}] {msg}"

        # For errors, append the traceback if available
        if level == xbmc.LOGERROR:
            exc_type, exc_value, exc_tb = sys.exc_info()
            if exc_type:
                formatted_msg += f"\nTraceback:\n{''.join(traceback.format_exception(exc_type, exc_value, exc_tb))}"

        xbmc.log(mask_secrets(formatted_msg), level)

def get_url(**kwargs):
    """
    Constructs a plugin URL with query parameters from the given keyword arguments

    Example:
        get_url(action='play', video_id='xFrBWp6BK') -> 'plugin://plugin.video.talk.cz/?action=play&video_id=xFrBWp6BK'
    """

    return '{0}?{1}'.format(_URL, urlencode(kwargs))

def get_image_path(image_name):
    """
    Convert image name to special Kodi path for addon resources

    Args:
        image_name (str): Image name to convert

    Returns:
        str: Special path for the image, or '' for an empty name
    """

    if not image_name:
        return ''
    return f'special://home/addons/{ADDON_ID}/resources/media/{image_name}'

def format_time(seconds):
    """
    Format seconds as 'H:MM:SS' or 'M:SS'.

    Example:
        format_time(4937) -> '1:22:17'
    """

    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f'{hours}:{minutes:02d}:{secs:02d}' if hours else f'{minutes}:{secs:02d}'

# 'STANDASHOW' in any letter case, also with a Czech ending ('STANDASHOWu':
# only the name is matched); not inside a domain or handle (standashow.cz,
# @StandaShow), which must stay as they are
_BRAND_RE = re.compile(r'(?<![\w@./])(STANDASHOW)(?!\.\w)', re.IGNORECASE)

def _showstanda(word):
    """'STANDASHOW' -> 'SHOWSTANDA', keeping the letter case of the original."""

    swapped = word[6:] + word[:6]  # 'STANDA' is 6 letters
    if word.isupper() or word.islower():
        return swapped
    if word[6].isupper():  # 'StandaShow' -> 'ShowStanda'
        return swapped
    return swapped.capitalize()  # 'Standashow' -> 'Showstanda'

def _brand_word(match):
    word = match.group(1)
    return _showstanda(word) if _ADDON.getSettingBool('showstanda_mode') else word

def brand_text(text):
    """
    The brand name as the user wants it: with the 'showstanda_mode' setting
    (the SHOWSTANDA easter egg from the site's account settings) every
    'STANDASHOW' becomes 'SHOWSTANDA'. For texts that are coloured already.
    """

    return _BRAND_RE.sub(_brand_word, text) if text else text

def highlight_brand(text):
    """
    Colour every 'STANDASHOW' in a text from the site (video title,
    description, STANDANEWS) green, as SHOWSTANDA in SHOWSTANDA mode.

    Example:
        highlight_brand('Novinky ze STANDASHOW') -> 'Novinky ze [COLOR limegreen]STANDASHOW[/COLOR]'
    """

    if not text:
        return text
    return _BRAND_RE.sub(lambda m: f'[COLOR limegreen]{_brand_word(m)}[/COLOR]', text)

def get_cast(playlist=None, title=''):
    """
    Cast list (xbmc.Actor objects) for a video.

    The site doesn't say who is in a video, so this comes from PLAYLIST_EXTRAS.
    Multi-topic news-roundup episodes (title normalized to use '•') feature
    the full STANDASHOW panel; outside a known playlist they are the only
    videos we can attribute.

    Args:
        playlist (str): Playlist slug the video is listed in, if known
        title (str): Normalized video title

    Returns:
        list: xbmc.Actor objects (possibly empty)
    """

    is_roundup = '•' in (title or '')
    if not playlist and is_roundup:
        playlist = 'podcasty'

    extras = PLAYLIST_EXTRAS.get(playlist or '')
    if not extras:
        return []

    cast = extras.get('cast', [])
    primary = extras.get('primary_cast')
    if primary and not is_roundup:
        cast = [member for member in cast if member['name'] in primary]

    actors = []
    for order, member in enumerate(cast):
        try:
            actors.append(xbmc.Actor(member['name'], 'Moderátor', order,
                                     get_image_path(member.get('image', ''))))
        except Exception as e:
            log(f"Error creating actor {member.get('name')}: {str(e)}", xbmc.LOGERROR)
    return actors

def set_episode_info(list_item, video_id, title, description, duration, date, playlist=None):
    """
    Metadata of a video, the same in listings and in the player.

    Args:
        list_item (xbmcgui.ListItem): Item to fill
        video_id (str): Public video ID
        title (str): Normalized video title
        description (str): Video description
        duration (int): Length in seconds (0 when unknown)
        date (str): Publication date 'YYYY-MM-DD' or ''
        playlist (str): Playlist slug the video is listed in, if known
    """

    info_tag = list_item.getVideoInfoTag()
    info_tag.setMediaType('episode')
    info_tag.setTitle(highlight_brand(title))
    info_tag.setTvShowTitle(brand_text('STANDASHOW'))
    info_tag.setPlot(highlight_brand(description))
    info_tag.setStudios([brand_text('STANDASHOW')])
    info_tag.setCountries(['Česká Republika'])
    info_tag.setGenres(['Podcast', 'Talk Show'])
    info_tag.setUniqueIDs({'standashow': video_id}, 'standashow')
    if duration:
        info_tag.setDuration(duration)
    if date:
        info_tag.setPremiered(date)
        info_tag.setFirstAired(date)
        info_tag.setYear(int(date[:4]))

    cast = get_cast(playlist, title)
    if cast:
        info_tag.setCast(cast)

def get_ip():
    """
    Show dialog with IP addresses and config page URL.
    This is useful for users who want to access the config page on a different
    device than the one running Kodi.
    """

    try:
        import xbmcgui
        import socket
        from .webconfig import start_server_thread, wait_for_access_code
        port = int(_ADDON.getSetting('config_port'))

        # This button is only enabled while the toggle is on, so pressing it is
        # the user's intent to use the page now. Start the server here: the
        # toggle is not saved until the settings dialog closes, so the startup
        # check in addon.py still sees it as off for this invocation.
        start_server_thread(force=True)
        code = wait_for_access_code()
        if not code:
            xbmcgui.Dialog().ok('Chyba', f'Konfigurační stránku se nepodařilo spustit. Port {port} možná používá jiný program, změňte ho v nastavení (Pokročilé).')
            return

        # Get all IP addresses
        ips = []

        # Method 1: Connect to external IP to get the actual network interface IP (most reliable)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(('8.8.8.8', 80))
                ip = s.getsockname()[0]
                if ip and ip != '127.0.0.1' and not ip.startswith('127.0.1.'):
                    ips.append(ip)
            finally:
                s.close()
        except OSError:
            pass

        # Method 2: Get all network interfaces (comprehensive but may include many IPs)
        try:
            hostname = socket.gethostname()
            for info in socket.getaddrinfo(hostname, None):
                ip = info[4][0]
                # Filter out localhost, IPv6, and 127.0.1.x addresses
                if (ip not in ips and
                    not ip.startswith('127.') and
                    not ip.startswith('::') and
                    ':' not in ip):  # Skip IPv6
                    ips.append(ip)
        except OSError:
            pass

        # Method 3: If all else fails, include localhost as last resort
        if not ips:
            ips.append('127.0.0.1')

        message = 'Konfigurační stránka je dostupná na adresách:\n\n'
        for ip in ips:
            message += f'http://{ip}:{port}/talk\n'
        message += f'\nPřístupový kód: [B]{code}[/B]\n\nNež cookie na stránce uložíte, zavřete nastavení tlačítkem OK.'

        xbmcgui.Dialog().ok('IP Adresy', message)

    except Exception as e:
        log(f"Error getting IP: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Nepodařilo se zjistit IP adresu')
