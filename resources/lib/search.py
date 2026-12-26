import xbmc
import xbmcgui
import xbmcplugin
from urllib.parse import quote
from .auth import require_session, fetch_page
from .constants import _HANDLE
from .menu import add_video_items
from .scraper import parse_video_cards
from .utils import log

def search():
    """
    Prompts the user to enter a search string and lists the search results
    """

    search_string = xbmcgui.Dialog().input('Hledat', type=xbmcgui.INPUT_ALPHANUM)

    if search_string:
        log(f"Searching for: {search_string}", xbmc.LOGINFO)
        list_search_results(search_string)
    else:
        # User cancelled — return to the previous screen
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)

def list_search_results(query):
    """
    Lists the search results for a query (standashow.cz/hledani?q=...).
    The site returns a single page of results, without pagination.

    Args:
        query (str): Text to search for
    """

    session = require_session()
    if not session:
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
        return

    try:
        html = fetch_page(session, f'/hledani?q={quote(query)}')
        if html is None:
            xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
            return

        cards = parse_video_cards(html)
        if not cards:
            log("No search results found", xbmc.LOGINFO)
            xbmcgui.Dialog().notification('Hledání', 'Žádné výsledky nenalezeny')
            xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
            return

        add_video_items(cards, session)

        xbmcplugin.setPluginCategory(_HANDLE, f'Hledání: {query}')
        xbmcplugin.setContent(_HANDLE, 'episodes')
        xbmcplugin.endOfDirectory(_HANDLE)

    except Exception as e:
        log(f"Error in list_search_results: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Chyba při vyhledávání')
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
