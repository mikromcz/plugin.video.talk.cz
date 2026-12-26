import sys
from urllib.parse import urlsplit
import xbmcaddon
from .scraper import BASE_URL  # defined there, scraper.py has no Kodi imports

_URL = sys.argv[0]  # Base URL of the addon
_HANDLE = int(sys.argv[1])  # Handle for the Kodi plugin instance
_ADDON = xbmcaddon.Addon()  # Instance of the addon
ADDON_ID = _ADDON.getAddonInfo('id')  # ID of the addon

SITE_DOMAIN = urlsplit(BASE_URL).netloc

# STANDASHOW YouTube channel (public "Čumil" live streams)
# https://www.youtube.com/@StandaShow
YT_CHANNEL_ID = 'UCeDNCzyWtX6Y1ThbVuxbrtw'

# Main menu. 'action' is the router action the item opens; 'path' (optional)
# is the site path a generic video listing is built from.
MENU_CATEGORIES = [
    {
        'name': '[COLOR limegreen]STANDANEWS[/COLOR]',
        'action': 'standanews',
        'description': 'Novinky na [COLOR limegreen]STANDASHOW[/COLOR].\n\nNadcházející streamy, zprávy a blog.',
        'image': 'fa-bullhorn-solid-full.png'
    },
    {
        'name': 'Nejnovější videa',
        'action': 'listing',
        'path': '/videa',
        'description': 'Všechna videa na [COLOR limegreen]STANDASHOW[/COLOR], od nejnovějšího.',
        'image': 'fa-star-solid-full.png'
    },
    {
        'name': 'Standa doporučuje',
        'action': 'recommended',
        'description': 'Výběr videí, která doporučuje [COLOR limegreen]Standa[/COLOR].',
        'image': 'fa-fire-flame-curved-solid-full.png'
    },
    {
        'name': 'Playlisty',
        'action': 'playlists',
        'description': 'Všechny playlisty na [COLOR limegreen]STANDASHOW[/COLOR].\n\n[COLOR limegreen]Podcasty[/COLOR]\n[COLOR limegreen]TECHGUYS[/COLOR]\n[COLOR limegreen]Rozhovory s odborníky[/COLOR]\n[COLOR limegreen]TALK archiv[/COLOR]\na další...',
        'image': 'fa-list-solid-full.png'
    },
    {
        'name': 'Hledat',
        'action': 'search',
        'description': 'Vyhledávání ve videích na [COLOR limegreen]STANDASHOW[/COLOR].',
        'image': 'fa-magnifying-glass-solid-full.png'
    },
    {
        'name': 'Živě',
        'action': 'live',
        'description': '[COLOR limegreen]STANDASHOW[/COLOR] živě!\n\n[COLOR limegreen]Čumil stream[/COLOR] - veřejný stream na YouTube\n[COLOR limegreen]VIP stream[/COLOR] - exkluzivní stream pro předplatitele\n\n[COLOR slategrey]Poznámka: Vyžaduje funkční doplněk YouTube.[/COLOR]',
        'image': 'fa-video-solid-full.png'
    }
]

# Extra metadata for known playlists, keyed by the playlist's URL slug
# (standashow.cz/<slug>). The site itself doesn't say who hosts what, so the
# cast lives here. Playlists not listed fall back to the defaults.
PLAYLIST_EXTRAS = {
    'podcasty': {
        # Regular 1-on-1 episodes only feature Standa; the full panel appears
        # on the multi-topic news-roundup episodes (title has '•', see
        # utils.get_cast())
        'primary_cast': ['Standa Hruška'],
        'cast': [
            {'name': 'Standa Hruška', 'image': 'creator-standa-hruska.jpg'},
            {'name': 'Tomáš Roud', 'image': 'creator-tomas-roud.jpg'},
            {'name': 'Richard Kraus', 'image': 'creator-richard-kraus.jpg'},
        ]
    },
    'techguys': {
        'cast': [
            {'name': 'Standa Hruška', 'image': 'creator-standa-hruska.jpg'},
            {'name': 'Kicom', 'image': 'creator-kicom.jpg'},
            {'name': 'David Grudl', 'image': 'creator-david-grudl.jpg'},
        ]
    },
    # Former TALK shows, sub-playlists of TALK archiv. 'image' is the show's
    # original TALK icon, used for the subfolder at the top of the archive
    'jadrna-veda': {
        'image': 'show-jadrna-veda.jpg',
        'cast': [
            {'name': 'Leoš Kyša', 'image': 'creator-leos-kysa.jpg'},
            {'name': 'Jelena Lenka Příplatová', 'image': 'creator-jelena-lenka-priplatova.jpg'},
            {'name': 'Kateřina Rohlenová', 'image': 'creator-katerina-rohlenova.jpg'},
        ]
    },
    'za-hranici': {
        'image': 'show-za-hranici.jpg',
        'cast': [
            {'name': 'Vladimír Váchal', 'image': 'creator-vladimir-vachal.jpg'},
        ]
    },
    'moviewitches': {
        'image': 'show-movie-witches.jpg',
        'cast': [
            {'name': 'Bety'},
            {'name': 'Baty'},
            {'name': 'Shial'},
        ]
    },
    'design-talk': {
        'image': 'show-design-talk.jpg',
        'cast': [
            {'name': 'Lukáš Veverka', 'image': 'creator-lukas-veverka.jpg'},
        ]
    },
}
