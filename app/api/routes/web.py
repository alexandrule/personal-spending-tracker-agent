"""Public web pages: landing pages (Romania and Moldova), privacy policy and terms of use.

The pages are static HTML files in ``app/web`` with a few ``{{token}}`` slots
that are filled in here. They need no authentication, no database and no
JavaScript.
"""

import os
import re
from functools import cache
from html import escape
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.core.config import get_settings

router = APIRouter(tags=["web"], include_in_schema=False)

WEB_DIR = Path(__file__).resolve().parents[2] / "web"

# Name shown in the header, the page titles and the legal texts. Not final:
# change it here and every page follows.
PRODUCT_NAME = "Registru PFA"

# The name shown instead of PRODUCT_NAME on a country's own landing pages. "PFA" is a
# Romanian legal form, so the Moldovan pages show a neutral name. Not final either: the
# owner decides. A country that is not listed here shows PRODUCT_NAME.
COUNTRY_DISPLAY_NAMES = {"md": "Registru"}

# Set to False once every [BRACKETED] placeholder in the legal pages is filled
# in and a lawyer has reviewed the texts. It removes the visible draft notice.
SHOW_LEGAL_DRAFT_NOTICE = True

BOT_USERNAME_ENV = "PFA_BOT_USERNAME"
# Used when PFA_BOT_USERNAME is unset or malformed. The hyphens make it an
# impossible Telegram username, so the link can never lead to someone else's bot.
PLACEHOLDER_BOT_USERNAME = "bot-username-nesetat"
_USERNAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{4,31}")

# Shown above the parts of the legal pages written for users in the Republic of Moldova,
# under the same switch as the notice at the top of the page.
MD_DRAFT_NOTICES = {
    "ro": (
        '<p class="draft" role="note"><strong>Ciornă pentru Republica Moldova</strong><br>'
        "Secțiunea aceasta a fost adăugată pentru utilizatorii din Republica Moldova și nu a "
        "fost încă verificată de un avocat din Republica Moldova.</p>"
    ),
    "en": (
        '<p class="draft" role="note"><strong>Draft for the Republic of Moldova</strong><br>'
        "This section was added for users in the Republic of Moldova and has not yet been "
        "reviewed by a lawyer in the Republic of Moldova.</p>"
    ),
}

DRAFT_NOTICES = {
    "ro": (
        '<p class="draft" role="note"><strong>Ciornă</strong><br>'
        "Acest document nu este încă final. Câmpurile dintre paranteze drepte urmează să fie "
        "completate, iar textul va fi verificat de un avocat înainte de lansare.</p>"
    ),
    "en": (
        '<p class="draft" role="note"><strong>Draft</strong><br>'
        "This document is not final yet. The fields in square brackets are still to be filled "
        "in, and the text will be reviewed by a lawyer before launch.</p>"
    ),
}

HEADERS = {
    "Cache-Control": "public, max-age=300",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    # The pages carry their own CSS and inline SVG and load nothing else.
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


def bot_username() -> str:
    """The bot's public username, without the leading @; never raises."""
    raw = os.environ.get(BOT_USERNAME_ENV, "").strip().lstrip("@")
    if _USERNAME_RE.fullmatch(raw):
        return raw
    return PLACEHOLDER_BOT_USERNAME


def display_name(country: str) -> str:
    """The product name as shown on the pages of one country ("ro" or "md")."""
    return COUNTRY_DISPLAY_NAMES.get(country, PRODUCT_NAME)


def price_stars() -> int:
    """The monthly price in Telegram Stars: the same setting the bot charges."""
    return get_settings().pfa_price_stars


@cache
def _read(name: str) -> str:
    return (WEB_DIR / name).read_text(encoding="utf-8")


def render_page(name: str, lang: str, *, legal: bool = False, country: str = "ro") -> str:
    username = bot_username()
    show_draft = legal and SHOW_LEGAL_DRAFT_NOTICE
    slots = {
        "{{css}}": _read("site.css"),
        "{{product_name}}": escape(display_name(country)),
        "{{product_name_md}}": escape(display_name("md")),
        "{{bot_username}}": escape(username),
        "{{bot_url}}": escape(f"https://t.me/{username}"),
        "{{price_stars}}": str(price_stars()),
        "{{draft_notice}}": DRAFT_NOTICES[lang] if show_draft else "",
        "{{md_draft_notice}}": MD_DRAFT_NOTICES[lang] if show_draft else "",
    }
    html = _read(name)
    for token, value in slots.items():
        html = html.replace(token, value)
    return html


def _page(name: str, lang: str, *, legal: bool = False, country: str = "ro") -> HTMLResponse:
    headers = {**HEADERS, "Content-Language": lang}
    return HTMLResponse(render_page(name, lang, legal=legal, country=country), headers=headers)


@router.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def landing_ro() -> HTMLResponse:
    return _page("landing.ro.html", "ro")


@router.api_route("/en", methods=["GET", "HEAD"], response_class=HTMLResponse)
def landing_en() -> HTMLResponse:
    return _page("landing.en.html", "en")


@router.api_route("/md", methods=["GET", "HEAD"], response_class=HTMLResponse)
def landing_md_ro() -> HTMLResponse:
    return _page("landing.md.ro.html", "ro", country="md")


@router.api_route("/md/en", methods=["GET", "HEAD"], response_class=HTMLResponse)
def landing_md_en() -> HTMLResponse:
    return _page("landing.md.en.html", "en", country="md")


@router.api_route("/confidentialitate", methods=["GET", "HEAD"], response_class=HTMLResponse)
def privacy_ro() -> HTMLResponse:
    return _page("privacy.ro.html", "ro", legal=True)


@router.api_route("/privacy", methods=["GET", "HEAD"], response_class=HTMLResponse)
def privacy_en() -> HTMLResponse:
    return _page("privacy.en.html", "en", legal=True)


@router.api_route("/termeni", methods=["GET", "HEAD"], response_class=HTMLResponse)
def terms_ro() -> HTMLResponse:
    return _page("terms.ro.html", "ro", legal=True)


@router.api_route("/terms", methods=["GET", "HEAD"], response_class=HTMLResponse)
def terms_en() -> HTMLResponse:
    return _page("terms.en.html", "en", legal=True)
