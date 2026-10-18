import re
import sys
import traceback
from urllib.parse import urlencode
import xbmc
from .constants import _URL, _ADDON, ADDON_ID, MENU_CATEGORIES, CREATOR_CATEGORIES, ARCHIVE_CATEGORIES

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
        formatted_msg = f"{_ADDON.getAddonInfo('id')}: [{function_name}] {msg}"

        # For errors, append the traceback if available
        if level == xbmc.LOGERROR:
            exc_type, exc_value, exc_tb = sys.exc_info()
            if exc_type:
                formatted_msg += f"\nTraceback:\n{''.join(traceback.format_exception(exc_type, exc_value, exc_tb))}"

        xbmc.log(formatted_msg, level)


def get_category_name(url):
    """
    Extract a meaningful category name from the URL or page content

    Args:
        url (str): URL to clean

    Returns:
        str: Category name or 'Videa' if not found

    Example:
        get_category_name('https://www.talktv.cz/posledni-videa?page=2') -> 'POSLEDNÍ VIDEA'
        get_category_name('https://www.talktv.cz/standashow') -> 'STANDASHOW'
    """

    # Go through all defined categories
    all_categories = MENU_CATEGORIES + CREATOR_CATEGORIES + ARCHIVE_CATEGORIES
    for category in all_categories:
        if category['url'] in url:
            log(f"category url: {category['url']}, category name: {category['name']}", xbmc.LOGDEBUG)
            return category['name']

    # If no category found, return 'Videa' as a fallback
    return 'Videa'

def get_url(**kwargs):
    """
    Constructs a URL with query parameters from the given keyword arguments

    Args:
        **kwargs: Query parameters as keyword arguments

    Returns:
        str: Constructed URL

    Example:
        get_url(category='posledni-videa', page=2) -> 'https://www.talktv.cz/posledni-videa?page=2'
    """

    return '{0}?{1}'.format(_URL, urlencode(kwargs))

def clean_url(url):
    """
    Clean URL by removing unnecessary query parameters
    Links from JSON API contain unnecessary query parameters that mess up the watched status in Kodi

    Args:
        url (str): URL to clean

    Returns:
        str: Cleaned URL

    Example:
        clean_url('https://www.talktv.cz/video/byvala-letuska-marika-mikusova-indove-na-palube-nejhorsi-zazitky-z-letadla-sex-s-piloty-obezita-v-letadle-instagram-keGzpmtA?tc=r-4f5d6302f489bb45edc0e7d6eb4e5ad1')
        -> 'https://www.talktv.cz/video/byvala-letuska-marika-mikusova-indove-na-palube-nejhorsi-zazitky-z-letadla-sex-s-piloty-obezita-v-letadle-instagram-keGzpmtA'
    """

    if '?' in url:
        base_url = url.split('?')[0]
        return base_url
    return url

def get_image_path(image_name):
    """
    Convert image name to special Kodi path for addon resources

    Args:
        image_name (str): Image name to convert

    Returns:
        str: Special path for the image
    """

    return f'special://home/addons/{ADDON_ID}/resources/media/{image_name}'

def clean_text(text):
    """
    Clean text from null characters and handle encoding

    Args:
        text (str): Text to clean

    Returns:
        str: Cleaned text or empty string if None

    Example:
        clean_text('Hello\x00') -> 'Hello'
    """

    if text is None:
        return ''
    return text.replace('\x00', '').strip()

def normalize_title(text):
    """
    Clean a scraped video title and normalize TALK.cz's topic separator to a
    single '•'. Multi-topic episodes (e.g. STANDASHOW's Sunday news roundup)
    join several short topics in the title, inconsistently using either a
    literal '->' or a unicode '→' arrow; this collapses both to '•' so the
    rest of the addon has one consistent marker to detect that format.

    Args:
        text (str): Raw title text

    Returns:
        str: Cleaned title with '->' / '→' replaced by '•'

    Example:
        normalize_title('Topic A -> Topic B → Topic C') -> 'Topic A • Topic B • Topic C'
    """
    return clean_text(text).replace('→', '•').replace('->', '•')

def convert_duration_to_seconds(duration_text):
    """
    Convert duration string (e.g., "1h42m" or "42m") to seconds

    Args:
        duration_text (str): Duration string like "1h42m" or "42m"

    Returns:
        int: Duration in seconds or 0 if parsing failed

    Example:
        convert_duration_to_seconds("1h42m") -> 6120
        convert_duration_to_seconds("42m") -> 2520
    """

    total_seconds = 0
    try:
        if 'h' in duration_text:
            # Format: "1h42m"
            hours, minutes = duration_text.split('h')
            minutes = minutes.strip('m')
            total_seconds = int(hours) * 3600 + int(minutes) * 60
        else:
            # Format: "42m"
            minutes = duration_text.strip('m')
            total_seconds = int(minutes) * 60
    except (ValueError, AttributeError):
        pass
    return total_seconds

_CZECH_MONTHS = {
    'ledna': '1',
    'února': '2',
    'března': '3',
    'dubna': '4',
    'května': '5',
    'června': '6',
    'července': '7',
    'srpna': '8',
    'září': '9',
    'října': '10',
    'listopadu': '11',
    'prosince': '12'
}

def parse_date(date_str):
    """
    Parse Czech date string to ISO format

    Args:
        date_str (str): Date string in Czech format like "1. ledna 2021"

    Returns:
        str: Date in ISO format like "2021-01-01" or empty string if parsing failed

    Example:
        parse_date("1. ledna 2021") -> "2021-01-01"
    """

    if not date_str:
        return ''

    try:
        day, month, year = date_str.split(' ')
        day = day.rstrip('.')  # Remove the dot after the day
        month = _CZECH_MONTHS.get(month.lower())
        if not month:
            return ''

        return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
    except Exception as e:
        log(f"Error parsing date {date_str}: {str(e)}", xbmc.LOGWARNING)
        return ''

def parse_video_description(soup):
    """
    Extract the publish date and description from a parsed TALK.cz video page.

    The 'details__info' block holds the date and the short description separated
    by a run of whitespace and a dash; 'details__description-text' holds the
    optional longer description shown below it.

    Args:
        soup (BeautifulSoup): Parsed video page

    Returns:
        tuple: (date, description), both '' when not present
    """

    date = ''
    description = ''

    details_element = soup.find('div', class_='details__info')
    if details_element:
        main_content = details_element.text.strip()
        parts = main_content.split('                -', 1)

        if len(parts) == 2:
            date = parts[0].strip()
            description = parts[1].strip()
        else:
            description = main_content

    description_element = soup.find('div', class_='details__description-text')
    if description_element:
        additional_description = description_element.text.strip()
        if additional_description:
            # Only add the separator if we have both descriptions
            description = f"{description}\n\n{additional_description}" if description else additional_description

    return date, description

def find_player_value(soup, key):
    """
    Read a numeric field out of the initPlayerComponent({...}) call in the
    video page footer, e.g. "videoId":1726 or "ssVideoPos":5899.

    Args:
        soup (BeautifulSoup): Parsed video page
        key (str): JSON key to read, e.g. 'videoId' or 'ssVideoPos'

    Returns:
        str: The raw digits, or None if the call or the key is not present
    """

    for script in soup.find_all('script'):
        if script.string and 'initPlayerComponent' in script.string:
            match = re.search(rf'"{key}":(\d+)', script.string)
            return match.group(1) if match else None
    return None

def _find_entry(field, value, sources=(CREATOR_CATEGORIES,)):
    """
    Find the first category entry whose `field` equals `value`.

    Args:
        field (str): Entry key to match on, e.g. 'name' or 'coloring'
        value: Value to match; a falsy value never matches
        sources (tuple): Category lists to search, in order

    Returns:
        dict: The matching entry, or None
    """
    if not value:
        return None
    for entries in sources:
        for entry in entries:
            if entry.get(field) == value:
                return entry
    return None

def get_creator_name_from_coloring(coloring_class):
    """
    Get creator name based on the coloring class from HTML.

    Args:
        coloring_class (str): HTML class like 'coloring-1', 'coloring-2', etc.

    Returns:
        str: Creator name or empty string if not found

    Example:
        get_creator_name_from_coloring('coloring-1') -> 'STANDASHOW'
    """
    if not coloring_class or not isinstance(coloring_class, str):
        return ''

    # Extract number from coloring-X
    try:
        coloring_number = coloring_class.split('-')[1]
        for creator in CREATOR_CATEGORIES:
            if creator['coloring'] == coloring_number:
                return creator['name']
    except (IndexError, KeyError):
        pass

    return ''

# Generic clearlogo shown for a recognized show/coloring that has no
# dedicated one of its own (see the 'clearlogo' field on CREATOR_CATEGORIES /
# ARCHIVE_CATEGORIES entries).
_DEFAULT_CLEARLOGO = 'clearlogo.png'

def _clearlogo_for(entry):
    """
    Resolve a category entry to its clearlogo path, honouring the
    'show_clearlogo' setting and falling back to the generic TALK logo.
    """
    if not entry or not _ADDON.getSettingBool('show_clearlogo'):
        return ''

    return get_image_path(entry.get('clearlogo') or _DEFAULT_CLEARLOGO)

def get_clearlogo_path(coloring):
    """
    Get the clearlogo image path for a given "coloring" number, matching the
    same numbering TALK.cz uses for its own coloring-N CSS classes. Falls back
    to a generic TALK logo when the matched entry has no clearlogo of its own.

    Local PNGs are used instead of TALK.cz's own remote
    https://www.talktv.cz/images/logo-N.svg assets because Kodi's texture
    cache can't reliably rasterize remote SVGs (art silently fails to load).

    Args:
        coloring (str): Coloring number, e.g. '1' (see CREATOR_CATEGORIES)

    Returns:
        str: Local clearlogo image path, or '' if disabled/unrecognized
    """
    return _clearlogo_for(_find_entry('coloring', str(coloring) if coloring else '',
                                      (CREATOR_CATEGORIES, ARCHIVE_CATEGORIES)))

def get_creator_clearlogo(creator_name):
    """
    Get a creator's clearlogo image path, looked up by name from CREATOR_CATEGORIES.
    Falls back to a generic TALK logo when the creator has no clearlogo of its own.

    Args:
        creator_name (str): Name of the creator

    Returns:
        str: Local clearlogo image path, or '' if disabled/not found
    """
    return _clearlogo_for(_find_entry('name', creator_name))

def get_creator_cast(creator_name, title=None):
    """
    Get cast list as xbmc.Actor objects for a given creator name.
    Supports both string and dictionary format for cast members with optional images.

    Some shows mix formats under one creator — e.g. STANDASHOW's regular
    1-on-1 episodes only feature Standa, while its Sunday news-roundup
    episodes (title normalized to use '•' as topic separator, see
    normalize_title()) feature the full panel. When a creator defines
    'primary_cast' and title has no '•', only those cast members are kept.

    Args:
        creator_name (str): Name of the creator
        title (str): Optional normalized video title, used to detect the
            multi-topic/news-roundup format via the '•' separator

    Returns:
        list: xbmc.Actor objects
    """

    cast_list = []

    creator = _find_entry('name', creator_name)
    if not creator:
        return cast_list

    # Normalize both supported formats (plain name, or dict with optional image)
    # into (name, image) pairs up front
    cast_data = []
    for actor_data in creator.get('cast', []):
        if isinstance(actor_data, str):
            cast_data.append((actor_data, ''))
        elif isinstance(actor_data, dict):
            cast_data.append((actor_data.get('name', ''), actor_data.get('image', '')))
        else:
            log(f"Invalid cast data format: {actor_data}", xbmc.LOGWARNING)

    primary_cast = creator.get('primary_cast')
    if primary_cast and title is not None and '•' not in title:
        cast_data = [(name, image) for name, image in cast_data if name in primary_cast]

    # Create proper Actor objects with name, role, order and thumbnail
    for i, (actor_name, actor_image) in enumerate(cast_data):
        if not actor_name:
            continue
        try:
            cast_list.append(xbmc.Actor(actor_name, 'Moderátor', i,
                                        get_image_path(actor_image) if actor_image else ''))
        except Exception as e:
            log(f"Error creating actor {actor_name}: {str(e)}", xbmc.LOGERROR)

    return cast_list

def get_creator_url(creator_name):
    """
    Get the creator's URL from CREATOR_CATEGORIES based on creator name

    Args:
        creator_name (str): Name of the creator

    Returns:
        str: URL of the creator's page or None if not found
    """
    creator = _find_entry('name', creator_name)
    return creator['url'] if creator else None

def get_ip():
    """
    Show dialog with IP addresses and config page URL.
    This is useful for users who want to access the config page on a different
    device than the one running Kodi.
    """

    try:
        import xbmcgui
        import socket
        from .webconfig import start_server_thread
        port = int(_ADDON.getSetting('config_port'))

        # This button is only enabled while the toggle is on, so pressing it is
        # the user's intent to use the page now. Start the server here: the
        # toggle is not saved until the settings dialog closes, so the startup
        # check in addon.py still sees it as off for this invocation.
        start_server_thread(force=True)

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

        # Method 3 above guarantees ips is never empty here
        message = 'Konfigurační stránka je dostupná na adresách:\n\n'
        for ip in ips:
            message += f'http://{ip}:{port}/talk\n'

        xbmcgui.Dialog().ok('IP Adresy', message)

    except Exception as e:
        log(f"Error getting IP: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Nepodařilo se zjistit IP adresu')
