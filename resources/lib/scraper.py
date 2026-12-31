"""
HTML parsing for standashow.cz.

Everything that knows about the site's markup lives here, and nothing here
imports Kodi modules, so the parsers can be tested outside Kodi against saved
pages (see dev/test_parser.py).

The site is server-rendered (Nette + Naja). Listings share one card markup:

    <a href="/video-xFrBWp6BK" data-video-preview-card="true">
        <img src="thumbnail"> <img data-video-preview ...>
        <p>Title</p> <span>1:22:47</span>
    </a>

"Load more" pagination is a Nette signal (?page=N&do=loadMore) answered with
JSON snippets when requested via AJAX - see parse_ajax_snippets().
"""

import re
from urllib.parse import parse_qsl, urljoin, urlsplit
from bs4 import BeautifulSoup
from bs4.element import Tag

BASE_URL = 'https://www.standashow.cz'

# Marker present only in pages rendered for a logged-in user (logout link)
LOGGED_IN_MARKER = '?do=logout'

_VIDEO_HREF_RE = re.compile(r'^/video-([A-Za-z0-9]+)')
_DURATION_RE = re.compile(r'^\d+(?::\d\d){1,2}$')  # '5:30', '1:22:47'
_PLAYLIST_RE = re.compile(r'https://vz-[^"\'\s<>]+?/playlist\.m3u8')

_CZECH_MONTHS = {
    'ledna': 1, 'února': 2, 'března': 3, 'dubna': 4, 'května': 5, 'června': 6,
    'července': 7, 'srpna': 8, 'září': 9, 'října': 10, 'listopadu': 11, 'prosince': 12
}


def _soup(html):
    """Accept raw HTML, an already parsed soup, or an element of one."""
    if isinstance(html, Tag):  # BeautifulSoup itself is a Tag too
        return html
    return BeautifulSoup(html or '', 'html.parser')


def absolute_url(url):
    """
    Turn an image URL from the site ('/uploads/...') into an absolute one.
    Anything but https (smb://, http://...) becomes '', Kodi would open it.
    """
    absolute = urljoin(BASE_URL + '/', url) if url else ''
    return absolute if absolute.startswith('https://') else ''


def is_video_id(text):
    """True for a public video ID ('xFrBWp6BK')."""
    return bool(re.fullmatch(r'[A-Za-z0-9]+', text or ''))


def is_safe_path(path):
    """
    True for a site path that only reads. Paths come from plugin:// URLs, which
    anyone can put into a .strm file or a playlist; of the site's signals
    (?do=...) only the pagination is let through, not e.g. ?do=logout.

    Parameter names must be plain, because PHP reads variants such as ' do' or
    'do[]' as 'do' too.
    """
    if not path.startswith('/'):
        return False
    return all(re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', name) and (name != 'do' or value == 'loadMore')
               for name, value in parse_qsl(urlsplit(path).query, keep_blank_values=True))


def site_path(url):
    """
    Reduce a site URL to its path + query ('/videa?page=2&do=loadMore'),
    so plugin URLs stay short and can't point at a foreign host.
    """
    if not url:
        return ''
    parts = urlsplit(url)
    return parts.path + (f'?{parts.query}' if parts.query else '')


def clean_text(text):
    """Strip whitespace and null characters; None becomes ''."""
    if text is None:
        return ''
    return text.replace('\x00', '').strip()


def normalize_title(text):
    """
    Normalize the topic separator used in multi-topic episode titles
    ('A -> B -> C' or 'A → B') to a single '•'.
    """
    return clean_text(text).replace('→', '•').replace('->', '•')


def duration_to_seconds(text):
    """
    Convert a card duration ('5:30', '1:22:47') to seconds; 0 when unparsable.
    """
    try:
        seconds = 0
        for part in clean_text(text).split(':'):
            seconds = seconds * 60 + int(part)
        return seconds
    except ValueError:
        return 0


def parse_czech_date(text):
    """
    Convert '29. listopadu 2026' to '2026-11-29'; '' when unparsable.
    """
    match = re.match(r'\s*(\d{1,2})\.\s*(\S+)\s+(\d{4})', text or '')
    if not match:
        return ''
    month = _CZECH_MONTHS.get(match.group(2).lower())
    if not month:
        return ''
    return f'{match.group(3)}-{month:02d}-{int(match.group(1)):02d}'


def is_logged_in(html):
    """True when the page was rendered for a logged-in user."""
    return LOGGED_IN_MARKER in (html or '')


# ---------------------------------------------------------------------------
# Video cards and pagination
# ---------------------------------------------------------------------------

def parse_video_cards(html):
    """
    Parse every video card on a page or snippet.

    Returns:
        list of dict: id, title, thumb, duration (seconds), duration_text
    """
    soup = _soup(html)
    cards = []
    seen = set()

    for card in soup.select('a[data-video-preview-card]'):
        match = _VIDEO_HREF_RE.match(card.get('href', ''))
        if not match:
            continue
        video_id = match.group(1)
        if video_id in seen:
            continue
        seen.add(video_id)

        title_el = card.find('p')
        # Not simply the first <span>: a video partly watched on the web has
        # an empty progress bar span over the thumbnail before it
        duration_el = card.find('span', string=lambda s: s and _DURATION_RE.match(s.strip()))
        # The first <img> is the thumbnail, the second (data-video-preview) the
        # animated hover preview
        thumb_el = next((img for img in card.find_all('img')
                         if not img.has_attr('data-video-preview')), None)

        duration_text = clean_text(duration_el.get_text()) if duration_el else ''
        cards.append({
            'id': video_id,
            'title': normalize_title(title_el.get_text() if title_el else ''),
            'thumb': absolute_url(thumb_el.get('src', '')) if thumb_el else '',
            'duration': duration_to_seconds(duration_text),
            'duration_text': duration_text,
        })

    return cards


def find_next_page(html):
    """
    Find the "Další" (load more) link of a paginated listing.

    Returns:
        str: Site path of the next page ('/videa?page=2&do=loadMore'), or None
    """
    link = _soup(html).select_one('a[data-load-more-trigger]')
    if link and link.get('href'):
        return site_path(link['href'])
    return None


def parse_ajax_snippets(data):
    """
    Pull the listing out of a Naja AJAX response to a loadMore signal:
    {"state": {...}, "snippets": {"snippet--videoItems": "...",
                                  "snippet--videoControls": "..."}}

    Returns:
        tuple: (cards, next_page_path or None)
    """
    snippets = (data or {}).get('snippets') or {}
    cards = parse_video_cards(snippets.get('snippet--videoItems', ''))
    next_page = find_next_page(snippets.get('snippet--videoControls', ''))
    return cards, next_page


def parse_listing_title(html):
    """Heading (h1) of a listing page, e.g. 'Všechna videa' or a playlist name."""
    h1 = _soup(html).find('h1')
    return clean_text(h1.get_text()) if h1 else ''


# ---------------------------------------------------------------------------
# Homepage
# ---------------------------------------------------------------------------

def _section_by_heading(soup, heading):
    """Find a homepage <section> by its (case-insensitive) h2 text."""
    for section in soup.find_all('section'):
        h2 = section.find('h2')
        if h2 and clean_text(h2.get_text()).lower() == heading.lower():
            return section
    return None


def parse_home_section(html, heading):
    """Video cards of a homepage section, e.g. 'Standa doporučuje'."""
    section = _section_by_heading(_soup(html), heading)
    return parse_video_cards(section) if section else []


def parse_live_stream(html):
    """
    The live-stream hero at the top of the homepage. For subscribers it links
    straight to the (unlisted) YouTube stream; logged out it links to /registrovat.

    Returns:
        dict: title, description, image, youtube_url (None when not a YouTube
        link) - or None when there's no live hero at all
    """
    soup = _soup(html)
    main = soup.find('main')
    hero = main.find('section') if main else None
    link = hero.find('a') if hero else None
    if not link:
        return None

    badge = link.find('span', class_='badge')
    if not badge or 'live' not in badge.get_text().lower():
        return None

    href = link.get('href', '')
    title = link.find('h1')
    desc = link.find('p')
    img = link.find('img')
    is_youtube = 'youtube.com' in href or 'youtu.be' in href
    return {
        'title': clean_text(title.get_text()) if title else '',
        'description': clean_text(desc.get_text()) if desc else '',
        'image': absolute_url(img.get('src', '')) if img else '',
        'youtube_url': href if is_youtube else None,
    }


def youtube_video_id(url):
    """
    Extract a YouTube video ID from youtube.com/live/ID, watch?v=ID or youtu.be/ID.
    """
    match = re.search(r'(?:/live/|[?&]v=|youtu\.be/)([A-Za-z0-9_-]{6,})', url or '')
    return match.group(1) if match else None


# ---------------------------------------------------------------------------
# Playlists
# ---------------------------------------------------------------------------

def parse_playlists(html):
    """
    Parse the /playlisty overview.

    Returns:
        list of dict: slug, name, image, count ('460 videí' or '')
    """
    soup = _soup(html)
    main = soup.find('main') or soup
    playlists = []

    for link in main.find_all('a', href=True):
        href = link['href']
        if not href.startswith('/') or href.startswith('/video-') or href == '/':
            continue
        texts = [clean_text(p.get_text()) for p in link.find_all('p')]
        if not texts:
            continue
        img = link.find('img')
        count = next((t for t in texts if re.search(r'\d+\s+vide', t)), '')
        name = next((t for t in texts if t != count), '')
        if not name:
            continue
        playlists.append({
            'slug': href.strip('/'),
            'name': name,
            'image': absolute_url(img.get('src', '')) if img else '',
            'count': count,
        })

    return playlists


def parse_subcategories(html):
    """
    Sub-playlists of a playlist page, from the tab bar under its header.

    TALK archiv has tabs for the former TALK shows (/moviewitches,
    /jadrna-veda, ...). Every tab page repeats the same bar; it lists
    the parent first, so sub-playlists are only returned on the parent page
    (the one whose own tab is the first and marked aria-current).

    Returns:
        list of dict: slug, name
    """
    main = _soup(html).find('main')
    if not main:
        return []
    for nav in main.find_all('nav'):
        links = [a for a in nav.find_all('a', href=True)
                 if a['href'].startswith('/') and '?' not in a['href']]
        if len(links) < 2 or not links[0].has_attr('aria-current'):
            continue
        return [{'slug': a['href'].strip('/'), 'name': clean_text(a.get_text())}
                for a in links[1:] if clean_text(a.get_text())]
    return []


# ---------------------------------------------------------------------------
# Video detail page and player
# ---------------------------------------------------------------------------

def _markdown_to_text(element):
    """Render a markdown-content block (p/ol/ul) as Kodi-friendly plain text."""
    blocks = []
    for child in element.find_all(['p', 'ol', 'ul', 'h2', 'h3'], recursive=False):
        if child.name in ('ol', 'ul'):
            items = [clean_text(li.get_text()) for li in child.find_all('li')]
            if child.name == 'ol':
                blocks.append('\n'.join(f'{i}. {text}' for i, text in enumerate(items, 1)))
            else:
                blocks.append('\n'.join(f'• {text}' for text in items))
        else:
            blocks.append(clean_text(child.get_text()))
    if not blocks:
        blocks.append(clean_text(element.get_text()))
    return '\n\n'.join(b for b in blocks if b)


def parse_description(html):
    """
    Date and full description of a video page.

    The full text lives in the hidden data-description-full block:
        <div><span>29. listopadu 2026 | </span><span class="markdown-content">intro</span></div>
        <div class="markdown-content">more paragraphs / chapter list</div>

    Returns:
        tuple: (date as 'YYYY-MM-DD' or '', description)
    """
    soup = _soup(html)
    full = soup.select_one('[data-description-full]')

    if full:
        date = ''
        parts = []
        for block in full.find_all('div', recursive=False):
            if 'markdown-content' in (block.get('class') or []):
                parts.append(_markdown_to_text(block))
                continue
            for span in block.find_all('span', recursive=False):
                if 'markdown-content' in (span.get('class') or []):
                    parts.append(clean_text(span.get_text()))
                elif not date:
                    date = parse_czech_date(span.get_text())
        return date, '\n\n'.join(p for p in parts if p)

    # No expandable block: the preview holds "date | text"
    preview = soup.select_one('[data-description-preview]')
    if not preview:
        return '', ''
    text = clean_text(preview.get_text())
    date_part, sep, rest = text.partition(' | ')
    date = parse_czech_date(date_part) if sep else ''
    return date, (clean_text(rest) if date else text)


def parse_video_page(html):
    """
    Parse a video detail page (/video-ID).

    Returns:
        dict: id, title, date, description, embed_url, duration, position
        (server-side resume position in seconds, 0 when none), progress_path.
        embed_url is '' when the page has no player (not subscribed / logged out).
    """
    soup = _soup(html)
    frame = soup.select_one('iframe[data-video-player-frame]')
    h1 = soup.find('h1')
    date, description = parse_description(soup)

    def _int_attr(name):
        try:
            return int(float(frame.get(name, 0))) if frame else 0
        except (TypeError, ValueError):
            return 0

    return {
        'id': frame.get('data-video-public-id', '') if frame else '',
        'title': normalize_title(h1.get_text()) if h1 else '',
        'date': date,
        'description': description,
        'embed_url': frame.get('data-video-player-src', '') if frame else '',
        'duration': _int_attr('data-duration-seconds'),
        'position': _int_attr('data-server-position'),
        'progress_path': site_path(frame.get('data-progress-url', '')) if frame else '',
    }


def is_embed_url(url):
    """True for the address of the Bunny Stream player, the only one the site uses."""
    parts = urlsplit(url)
    return parts.scheme == 'https' and parts.netloc == 'player.mediadelivery.net'


def parse_embed_playlist(html):
    """
    Find the signed HLS master playlist in a Bunny Stream embed page
    (player.mediadelivery.net/embed/...). The token is part of the URL path,
    so variants ('720p/video.m3u8') and MP4 renditions ('play_720p.mp4') can
    be addressed relative to it.

    Returns:
        str: playlist.m3u8 URL, or None
    """
    match = _PLAYLIST_RE.search(html or '')
    return match.group(0).replace('&amp;', '&') if match else None


def parse_hls_resolutions(m3u8_text):
    """
    Heights available in an HLS master playlist, e.g. [1080, 720, 480, 360, 240].
    """
    heights = {int(h) for h in re.findall(r'RESOLUTION=\d+x(\d+)', m3u8_text or '')}
    return sorted(heights, reverse=True)


def filter_hls_master(m3u8_text, drop_heights):
    """
    Remove variants from an HLS master playlist.

    Args:
        m3u8_text (str): Master playlist
        drop_heights (iterable): Heights to remove, e.g. [720]

    Returns:
        str: The playlist without those variants' #EXT-X-STREAM-INF lines and
        the URI lines that follow them
    """
    drop = set(drop_heights)
    lines = m3u8_text.splitlines()
    kept = []
    skip_uri = False
    for line in lines:
        if skip_uri:
            if line.strip() and not line.startswith('#'):
                skip_uri = False
                continue
        if line.startswith('#EXT-X-STREAM-INF'):
            match = re.search(r'RESOLUTION=\d+x(\d+)', line)
            if match and int(match.group(1)) in drop:
                skip_uri = True
                continue
        kept.append(line)
    return '\n'.join(kept) + '\n'


# ---------------------------------------------------------------------------
# STANDANEWS
# ---------------------------------------------------------------------------

def parse_news(html):
    """
    Parse STANDANEWS cards (/standanews or the homepage section).

    Returns:
        list of dict: path, title, tag ('ZPRÁVA', 'BLOG', 'PŘIPRAVUJEME'...),
        text (teaser), image
    """
    soup = _soup(html)
    items = []
    seen = set()
    for card in soup.select('a[data-standanews-open]'):
        path = site_path(card.get('href', ''))
        if not path or path in seen:
            continue
        seen.add(path)
        title = card.find(['h3', 'h2'])
        tag = card.find('span', class_='badge')
        text = card.find('p')
        img = card.find('img')
        items.append({
            'path': path,
            'title': clean_text(title.get_text()) if title else '',
            'tag': clean_text(tag.get_text()) if tag else '',
            'text': clean_text(text.get_text()) if text else '',
            'image': absolute_url(img.get('src', '')) if img else '',
        })
    return items


def parse_news_detail(html):
    """
    A STANDANEWS post page with its comments. The post opens in a modal on
    the site; loaded directly, it is rendered into #snippet--standanewsDetailModal:
    an <article> (h1, date <p>, the text as .markdown-content twice - a hidden
    copy for one layout, a visible one for the other) followed by the
    comments, each an article#comment-<id> (author in <strong>, <time
    datetime>, text <p>, likes in the like button). Replies are indented
    with an 'ml-8' class and follow the comment they answer.

    Returns:
        dict: title, date ('1. prosince 2026'), text, comments (list of
        dict: author, time (ISO 8601, UTC), text, likes (int), reply (bool)),
        or None when the page has no post
    """
    soup = _soup(html)
    container = soup.select_one('#snippet--standanewsDetailModal')
    post = container.find('article') if container else None
    if not post:
        return None

    title_el = post.find('h1')
    date_el = title_el.find_next_sibling('p') if title_el else None

    text = ''
    bodies = post.select('.markdown-content')
    visible = [b for b in bodies if 'hidden' not in (b.parent.get('class') or [])]
    if visible or bodies:
        text = _markdown_to_text((visible or bodies)[0])

    comments = []
    for article in container.select('article[id^="comment-"]'):
        author = article.find('strong')
        time_el = article.find('time')
        body = article.find('p')
        like = article.select_one('button[aria-label] span')
        likes = clean_text(like.get_text()) if like else ''
        comments.append({
            'author': clean_text(author.get_text()) if author else '',
            'time': time_el.get('datetime', '') if time_el else '',
            # Keep the line breaks of the comment (whitespace-pre-wrap)
            'text': clean_text(body.get_text()) if body else '',
            'likes': int(likes) if likes.isdigit() else 0,
            'reply': 'ml-8' in (article.get('class') or []),
        })

    return {
        'title': clean_text(title_el.get_text()) if title_el else '',
        'date': clean_text(date_el.get_text()) if date_el else '',
        'text': text,
        'comments': comments,
    }
