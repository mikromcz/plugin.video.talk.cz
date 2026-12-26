from datetime import datetime
import xbmc
import xbmcgui
import xbmcplugin
from .auth import require_session, fetch_page
from .constants import _HANDLE
from .scraper import parse_news, parse_news_detail
from .utils import log, get_url, highlight_brand, brand_text

def format_news_label(tag, title):
    """
    Label for a STANDANEWS item: '[tag] • title' with the tag highlighted.
    Also used by the monitor, so 'last seen' comparisons match the listing.
    """
    return f"[COLOR limegreen]{tag}[/COLOR] • {title}" if tag else title

def list_standanews():
    """
    Lists STANDANEWS posts (standashow.cz/standanews): upcoming streams
    (PŘIPRAVUJEME), announcements (ZPRÁVA) and blog posts (BLOG).
    """

    session = require_session()
    if not session:
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
        return

    try:
        html = fetch_page(session, '/standanews')
        if html is None:
            xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)
            return

        # Same context menu on every item: force an immediate STANDANEWS check
        context_menu = [('Zkontrolovat STANDANEWS', f"RunPlugin({get_url(action='check_standanews')})")]

        for item in parse_news(html):
            # Colouring only here: the monitor compares plain labels
            label = format_news_label(item['tag'], highlight_brand(item['title']))
            list_item = xbmcgui.ListItem(label=label)
            list_item.addContextMenuItems(context_menu)
            list_item.setArt({'thumb': item['image'], 'icon': item['image'], 'poster': item['image']})

            text = highlight_brand(item['text'])
            plot = f"[COLOR limegreen]{item['tag']}[/COLOR]\n\n{text}" if item['tag'] else text
            info_tag = list_item.getVideoInfoTag()
            info_tag.setTitle(highlight_brand(item['title']))
            info_tag.setPlot(plot)
            info_tag.setStudios(['STANDANEWS'])
            info_tag.setCountries(['Česká Republika'])

            # The teaser travels along as a fallback in case the post page
            # can't be read
            url = get_url(action='standanews_post', path=item['path'],
                          title=item['title'], text=item['text'])
            xbmcplugin.addDirectoryItem(_HANDLE, url, list_item, isFolder=False)

        xbmcplugin.setPluginCategory(_HANDLE, 'STANDANEWS')
        xbmcplugin.setContent(_HANDLE, 'files')
        xbmcplugin.endOfDirectory(_HANDLE)

    except Exception as e:
        log(f"Error in list_standanews: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Chyba při načítání STANDANEWS')
        xbmcplugin.endOfDirectory(_HANDLE, succeeded=False)

def _format_comment_time(iso_time):
    """'2026-12-04T21:52:35+00:00' (UTC) -> '4. 12. 2026 22:52' in local time."""

    try:
        when = datetime.fromisoformat(iso_time).astimezone()
    except (TypeError, ValueError):
        return ''
    return f'{when.day}. {when.month}. {when.year} {when:%H:%M}'

def _format_post(post):
    """
    Text viewer content of a STANDANEWS post: date, text and comments with
    the commenters' names in green. Replies are indented under the comment
    they answer.
    """

    parts = []
    if post['date']:
        parts.append(f"[COLOR grey]{post['date']}[/COLOR]")
    if post['text']:
        parts.append(highlight_brand(post['text']))

    comments = post['comments']
    if comments:
        parts.append(f'[B]Komentáře ({len(comments)})[/B]')
    for comment in comments:
        meta = [_format_comment_time(comment['time'])]
        if comment['likes']:
            meta.append(f"líbí se: {comment['likes']}")
        header = f"[COLOR limegreen]{comment['author']}[/COLOR]"
        meta_text = ' · '.join(m for m in meta if m)
        if meta_text:
            header += f'  [COLOR grey]{meta_text}[/COLOR]'

        lines = [header] + highlight_brand(comment['text']).splitlines()
        indent = '        ' if comment['reply'] else ''
        if comment['reply']:
            lines[0] = '» ' + lines[0]
            lines[1:] = ['   ' + line for line in lines[1:]]
        parts.append('\n'.join(indent + line for line in lines))

    return '\n\n'.join(parts)

def show_post(path, title='', text=''):
    """
    Show a STANDANEWS post in a text viewer.

    Args:
        path (str): Site path of the post ('/standanews/slug')
        title (str): Title from the listing, used if the page has none
        text (str): Teaser from the listing, used if the page can't be read
    """

    try:
        content = ''
        session = require_session()
        if session:
            html = fetch_page(session, path)
            post = parse_news_detail(html) if html else None
            if post:
                title = post['title'] or title
                content = _format_post(post)

        content = content or highlight_brand(text)
        xbmcgui.Dialog().textviewer(brand_text(title) or 'STANDANEWS', content)

    except Exception as e:
        log(f"Error in show_post: {str(e)}", xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Chyba', 'Chyba při zobrazení novinky')
