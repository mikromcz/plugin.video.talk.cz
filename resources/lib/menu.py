from concurrent.futures import ThreadPoolExecutor
import xbmc
import xbmcgui
import xbmcplugin
from .auth import require_session, fetch_page, fetch_ajax
from .cache import get_video_details
from .constants import _HANDLE, MENU_CATEGORIES, PLAYLIST_EXTRAS
from .scraper import (parse_video_cards, find_next_page, parse_ajax_snippets, parse_listing_title,
                      parse_playlists, parse_home_section, parse_subcategories)
from .utils import get_url, get_image_path, log, highlight_brand, brand_text, set_episode_info

def _add_next_page_item(url):
    """
    Add the shared "next page" directory item pointing at the given URL.
    Used by every paginated listing so the label and icon stay identical.

    Args:
        url (str): Plugin URL the item navigates to.
    """

    image_path = get_image_path('fa-folder-next-solid-full.png')
    next_item = xbmcgui.ListItem(label='Další strana')
    next_item.setArt({
        'icon': image_path,
        'thumb': image_path
    })
    xbmcplugin.addDirectoryItem(_HANDLE, url, next_item, isFolder=True)

def _set_folder_info(list_item, title, plot):
    """Shared metadata for folder items (menu entries, playlists)."""

    info_tag = list_item.getVideoInfoTag()
    info_tag.setTitle(title)
    info_tag.setPlot(plot)
    info_tag.setStudios([brand_text('STANDASHOW')])
    info_tag.setCountries(['Česká Republika'])
    info_tag.setGenres(['Directory'])

def list_menu():
    """
    Lists the main menu categories available in the addon
    """

    for category in MENU_CATEGORIES:
        list_item = xbmcgui.ListItem(label=category['name'])
        image_path = get_image_path(category['image'])
        list_item.setArt({'thumb': image_path, 'icon': image_path})
        _set_folder_info(list_item, category['name'], brand_text(category['description']))

        params = {'action': category['action']}
        if category.get('path'):
            params['path'] = category['path']
        xbmcplugin.addDirectoryItem(_HANDLE, get_url(**params), list_item, isFolder=True)

    xbmcplugin.setContent(_HANDLE, 'files')
    xbmcplugin.endOfDirectory(_HANDLE)

def list_playlists():
    """
    Lists the playlists from standashow.cz/playlisty
    """

    session = require_session()
    if not session:
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
        return

    try:
        html = fetch_page(session, '/playlisty')
        playlists = parse_playlists(html) if html else []
        if not playlists:
            log("No playlists found", xbmc.LOGERROR)
            xbmcgui.Dialog().notification('Chyba', 'Nepodařilo se načíst playlisty')
            xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
            return

        for playlist in playlists:
            label = playlist['name']
            list_item = xbmcgui.ListItem(label=label)
            list_item.setArt({'thumb': playlist['image'], 'icon': playlist['image'],
                              'fanart': playlist['image']})
            plot = f"[COLOR limegreen]{label}[/COLOR]"
            if playlist['count']:
                plot += f"\n\n{playlist['count']}"
            _set_folder_info(list_item, label, plot)

            url = get_url(action='listing', path=f"/{playlist['slug']}", playlist=playlist['slug'])
            xbmcplugin.addDirectoryItem(_HANDLE, url, list_item, isFolder=True)

        xbmcplugin.setPluginCategory(_HANDLE, 'Playlisty')
        xbmcplugin.setContent(_HANDLE, 'files')
        xbmcplugin.endOfDirectory(_HANDLE)

    except Exception as e:
        log(f"Error in list_playlists: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Nepodařilo se načíst playlisty')
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)

def _add_subcategory_items(subcategories, parent_title):
    """
    Add sub-playlists (tabs of a playlist page, see scraper.parse_subcategories)
    as folders. Each one is a regular paginated listing of its own.

    Args:
        subcategories (list): slug, name
        parent_title (str): Title of the playlist they belong to
    """

    for sub in subcategories:
        list_item = xbmcgui.ListItem(label=f"[COLOR limegreen]{sub['name']}[/COLOR]")
        image = get_image_path(PLAYLIST_EXTRAS.get(sub['slug'], {}).get('image', ''))
        if image:
            list_item.setArt({'thumb': image, 'icon': image, 'poster': image})
        plot = f"[COLOR limegreen]{sub['name']}[/COLOR]"
        if parent_title:
            plot += f"\n\nPořad z playlistu {parent_title}"
        _set_folder_info(list_item, sub['name'], plot)

        url = get_url(action='listing', path=f"/{sub['slug']}", playlist=sub['slug'])
        xbmcplugin.addDirectoryItem(_HANDLE, url, list_item, isFolder=True)

def list_videos(path, playlist=None, title=None):
    """
    Lists videos from a paginated listing ('/videa', '/podcasty', ...).

    The first page is a regular HTML page; following pages are requested the
    way the site's "Další" button does it - a Nette loadMore signal returning
    JSON snippets. Each page links to the next one, so the "next page" item
    just carries that link along.

    Args:
        path (str): Site path, e.g. '/videa' or '/videa?page=2&do=loadMore'
        playlist (str): Playlist slug, used for the cast
        title (str): Listing title, remembered from the first page
    """

    session = require_session()
    if not session:
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
        return

    try:
        log(f"Listing videos: {path}", xbmc.LOGINFO)

        if 'do=loadMore' in path:
            data = fetch_ajax(session, path)
            if data is None:
                xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
                return
            cards, next_page = parse_ajax_snippets(data)
        else:
            html = fetch_page(session, path)
            if html is None:
                xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
                return
            cards = parse_video_cards(html)
            next_page = find_next_page(html)
            title = title or parse_listing_title(html)
            # TALK archiv: the former shows' tabs become subfolders at the top
            _add_subcategory_items(parse_subcategories(html), title)

        if not cards:
            log(f"No videos found at {path}", xbmc.LOGWARNING)

        add_video_items(cards, session, playlist)

        if next_page:
            params = {'action': 'listing', 'path': next_page}
            if playlist:
                params['playlist'] = playlist
            if title:
                params['title'] = title
            _add_next_page_item(get_url(**params))

        xbmcplugin.setPluginCategory(_HANDLE, title or 'Videa')
        xbmcplugin.setContent(_HANDLE, 'episodes')
        xbmcplugin.endOfDirectory(_HANDLE)

    except Exception as e:
        log(f"Error in list_videos: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Chyba při načítání videí')
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)

def list_recommended():
    """
    Lists the "Standa doporučuje" section of the homepage.
    """

    session = require_session()
    if not session:
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
        return

    try:
        html = fetch_page(session, '/')
        cards = parse_home_section(html, 'Standa doporučuje') if html else []
        if not cards:
            log("Recommended section not found on homepage", xbmc.LOGWARNING)
            xbmcgui.Dialog().notification('Standa doporučuje', 'Nepodařilo se načíst doporučená videa')
            xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
            return

        add_video_items(cards, session)

        xbmcplugin.setPluginCategory(_HANDLE, 'Standa doporučuje')
        xbmcplugin.setContent(_HANDLE, 'episodes')
        xbmcplugin.endOfDirectory(_HANDLE)

    except Exception as e:
        log(f"Error in list_recommended: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Chyba při načítání videí')
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)

def build_video_item(card, session, playlist=None):
    """
    Create a playable ListItem from a parsed video card (scraper.parse_video_cards).

    Fetches (or reads from cache) the video page for its date and description.

    Args:
        card (dict): id, title, thumb, duration, duration_text
        session (requests.Session): The session for making HTTP requests
        playlist (str): Playlist slug the video is listed in, if known

    Returns:
        xbmcgui.ListItem
    """

    video_id = card['id']

    list_item = xbmcgui.ListItem(highlight_brand(card['title']))
    list_item.setProperty('IsPlayable', 'true')
    list_item.setIsFolder(False)
    list_item.setArt({'thumb': card['thumb'], 'icon': card['thumb'], 'fanart': card['thumb']})

    description, date = get_video_details(session, video_id)
    set_episode_info(list_item, video_id, card['title'], description, card['duration'], date, playlist)
    list_item.setProperty('Duration', card['duration_text'])

    # Kodi keeps its own resume position for this plugin URL; the web position
    # is offered separately (context menu) so the two never overwrite each other
    list_item.addContextMenuItems([
        ('Pokračovat od pozice na webu', f'RunPlugin({get_url(action="resume_web", video_id=video_id)})'),
        ('Přehrát (zeptat se na kvalitu)', f'RunPlugin({get_url(action="select_quality", video_id=video_id)})'),
    ])

    return list_item

def add_video_items(cards, session, playlist=None):
    """
    Add parsed video cards to the Kodi directory.

    Fetching each video's page (for its description) is the slow part of
    building a listing, so items are built concurrently via a thread pool.
    Results are added in the original order.

    Args:
        cards (list): Parsed cards from scraper.parse_video_cards
        session (requests.Session): The session for making HTTP requests
        playlist (str): Playlist slug the videos are listed in, if known
    """

    if not cards:
        return

    results = [None] * len(cards)

    def _build(index, card):
        try:
            results[index] = build_video_item(card, session, playlist)
        except Exception as e:
            log(f"Error processing video {card.get('id')}: {str(e)}", xbmc.LOGERROR)

    with ThreadPoolExecutor(max_workers=min(6, len(cards))) as executor:
        executor.map(_build, range(len(cards)), cards)

    for card, list_item in zip(cards, results):
        if list_item:
            url = get_url(action='play', video_id=card['id'])
            xbmcplugin.addDirectoryItem(_HANDLE, url, list_item, isFolder=False)
