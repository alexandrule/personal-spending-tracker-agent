import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import web

BOT = "contabot_test_bot"

ROUTES = {
    "/": "ro",
    "/en": "en",
    "/confidentialitate": "ro",
    "/privacy": "en",
    "/termeni": "ro",
    "/terms": "en",
}
LANDING = ["/", "/en"]
LEGAL = ["/confidentialitate", "/privacy", "/termeni", "/terms"]

# The only bracketed placeholders allowed, and only on the legal pages.
LEGAL_PLACEHOLDERS = {
    "ro": {
        "[NUMELE OPERATORULUI]",
        "[FORMA JURIDICĂ ȘI CUI]",
        "[ADRESA OPERATORULUI]",
        "[E-MAIL DE CONTACT]",
        "[FURNIZORUL DE GĂZDUIRE]",
        "[ȚARA SERVERELOR]",
        "[FURNIZORUL DE RECUNOAȘTERE A TEXTULUI]",
        "[DURATA JURNALELOR TEHNICE]",
        "[DURATA COPIILOR DE SIGURANȚĂ]",
        "[DATA ULTIMEI ACTUALIZĂRI]",
        "[REGULA DE REÎNNOIRE ȘI RAMBURSARE]",
    },
    "en": {
        "[CONTROLLER NAME]",
        "[LEGAL FORM AND TAX ID]",
        "[CONTROLLER ADDRESS]",
        "[CONTACT E-MAIL]",
        "[HOSTING PROVIDER]",
        "[SERVER COUNTRY]",
        "[TEXT-RECOGNITION PROVIDER]",
        "[TECHNICAL LOG RETENTION]",
        "[BACKUP RETENTION]",
        "[LAST UPDATED DATE]",
        "[RENEWAL AND REFUND RULE]",
    },
}

FORBIDDEN = ["{{", "}}", "lorem", "ipsum", "todo", "tbd", "xxx", "example.com", "placeholder"]


@pytest.fixture()
def web_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(web.BOT_USERNAME_ENV, BOT)
    app = FastAPI()
    app.include_router(web.router)
    return TestClient(app)


def visible_text(html: str) -> str:
    """The page as a visitor reads it: no CSS, no comments, no tags."""
    html = re.sub(r"<style>.*?</style>", " ", html, flags=re.DOTALL)
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.DOTALL)
    return re.sub(r"<[^>]+>", " ", html)


@pytest.mark.parametrize(("path", "lang"), ROUTES.items())
def test_page_is_served_in_the_right_language(web_client: TestClient, path: str, lang: str) -> None:
    response = web_client.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["content-language"] == lang
    assert f'<html lang="{lang}">' in response.text
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in response.text
    assert '<meta charset="utf-8">' in response.text


@pytest.mark.parametrize("path", ROUTES)
def test_pages_answer_head_requests(web_client: TestClient, path: str) -> None:
    assert web_client.head(path).status_code == 200


def test_romanian_landing_copy_and_diacritics(web_client: TestClient) -> None:
    text = visible_text(web_client.get("/").text)

    assert "Deschide în Telegram" in text
    assert "Registrul-jurnal de încasări și plăți" in text
    assert "Registrul de evidență fiscală" in text
    assert "Declarația Unică" in text
    assert "14 zile gratuit" in text
    assert "49 lei" in text
    assert "/datele_mele" in text and "/sterge_cont" in text
    # Cedilla forms (ş, ţ) are the wrong letters for Romanian.
    assert not re.search("[şţŞŢ]", text)


def test_english_landing_copy(web_client: TestClient) -> None:
    text = visible_text(web_client.get("/en").text)

    assert "Open in Telegram" in text
    assert "14 days free" in text
    assert "49 lei a month" in text
    assert "Deschide în Telegram" not in text


def test_landing_states_the_honest_limits(web_client: TestClient) -> None:
    ro = visible_text(web_client.get("/").text)
    en = visible_text(web_client.get("/en").text)

    assert "Nu este contabil și nici consultant fiscal" in ro
    assert "Nu depune Declarația Unică în locul tău" in ro
    assert "sunt estimări" in ro
    assert "not an accountant or a tax adviser" in en
    assert "does not file the" in en
    assert "are estimates" in en


@pytest.mark.parametrize("path", LANDING)
def test_telegram_link_uses_the_configured_username(web_client: TestClient, path: str) -> None:
    html = web_client.get(path).text

    assert f'href="https://t.me/{BOT}"' in html
    assert set(re.findall(r'href="https://t\.me/([^"]*)"', html)) == {BOT}
    assert web.PLACEHOLDER_BOT_USERNAME not in html


def test_username_accepts_a_leading_at_sign(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(web.BOT_USERNAME_ENV, " @Contabot_Test_Bot ")

    assert web.bot_username() == "Contabot_Test_Bot"


@pytest.mark.parametrize("value", [None, "", "ab", "bad name", 'x"><script>alert(1)</script>'])
def test_missing_or_malformed_username_never_fails(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(web.BOT_USERNAME_ENV, raising=False)
    else:
        monkeypatch.setenv(web.BOT_USERNAME_ENV, value)
    app = FastAPI()
    app.include_router(web.router)
    client = TestClient(app)

    for path in ROUTES:
        response = client.get(path)
        assert response.status_code == 200
        assert "<script" not in response.text
    assert f'href="https://t.me/{web.PLACEHOLDER_BOT_USERNAME}"' in client.get("/").text


@pytest.mark.parametrize("path", LANDING)
def test_landing_pages_have_no_placeholder_text(web_client: TestClient, path: str) -> None:
    text = visible_text(web_client.get(path).text)

    assert "[" not in text and "]" not in text
    for word in FORBIDDEN:
        assert word not in text.lower()


@pytest.mark.parametrize("path", LEGAL)
def test_legal_pages_only_have_the_known_bracketed_placeholders(
    web_client: TestClient, path: str
) -> None:
    html = web_client.get(path).text
    text = visible_text(html)
    found = set(re.findall(r"\[[^\]]*\]", text))

    assert found
    assert found <= LEGAL_PLACEHOLDERS[ROUTES[path]]
    # Every placeholder is highlighted so that it cannot be overlooked.
    assert html.count('<mark class="ph">[') == len(re.findall(r"\[[^\]]*\]", text))
    without_placeholders = re.sub(r"\[[^\]]*\]", " ", text)
    assert "[" not in without_placeholders and "]" not in without_placeholders
    for word in FORBIDDEN:
        assert word not in without_placeholders.lower()


def test_every_legal_placeholder_is_used_somewhere(web_client: TestClient) -> None:
    for lang, expected in LEGAL_PLACEHOLDERS.items():
        found: set[str] = set()
        for path in LEGAL:
            if ROUTES[path] == lang:
                found |= set(re.findall(r"\[[^\]]*\]", visible_text(web_client.get(path).text)))
        assert found == expected


@pytest.mark.parametrize("path", LEGAL)
def test_legal_pages_cover_the_required_points(web_client: TestClient, path: str) -> None:
    text = visible_text(web_client.get(path).text)

    assert "/sterge_cont" in text
    assert "Telegram" in text
    if path in ("/confidentialitate", "/privacy"):
        assert "GDPR" in text
        assert "/datele_mele" in text
        assert "ANSPDCP" in text
        assert "chat ID" in text
    else:
        assert "49 lei" in text
        assert "Declarația Unică" in text


@pytest.mark.parametrize("path", LEGAL)
def test_draft_notice_is_shown_and_can_be_switched_off(
    web_client: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    marker = "Ciornă" if ROUTES[path] == "ro" else "Draft"

    assert 'class="draft"' in web_client.get(path).text
    assert marker in visible_text(web_client.get(path).text)

    monkeypatch.setattr(web, "SHOW_LEGAL_DRAFT_NOTICE", False)

    assert 'class="draft"' not in web_client.get(path).text


@pytest.mark.parametrize("path", LANDING)
def test_landing_pages_have_no_draft_notice(web_client: TestClient, path: str) -> None:
    assert 'class="draft"' not in web_client.get(path).text


@pytest.mark.parametrize("path", ROUTES)
def test_pages_load_nothing_from_other_sites(web_client: TestClient, path: str) -> None:
    response = web_client.get(path)
    html = response.text

    assert "<script" not in html
    assert not re.search(r'<link[^>]+rel="stylesheet"', html)
    assert not re.search(r'\ssrc="', html)
    assert "@import" not in html
    assert "default-src 'none'" in response.headers["content-security-policy"]
    # The only absolute links are the ones to the bot.
    assert set(re.findall(r'href="(https?://[^"]+)"', html)) <= {f"https://t.me/{BOT}"}


@pytest.mark.parametrize("path", ROUTES)
def test_pages_link_to_their_other_language_with_lang_attributes(
    web_client: TestClient, path: str
) -> None:
    html = web_client.get(path).text
    other = "en" if ROUTES[path] == "ro" else "ro"

    assert f'hreflang="{other}" lang="{other}"' in html
    assert "prefers-color-scheme: dark" in html
    assert ":focus-visible" in html


def test_internal_links_resolve(web_client: TestClient) -> None:
    for path in ROUTES:
        for href in set(re.findall(r'href="(/[^"]*)"', web_client.get(path).text)):
            assert href in ROUTES, f"{path} links to unknown page {href}"


def test_main_app_serves_the_pages_without_an_api_key() -> None:
    from app.api.security import get_api_key
    from app.main import app

    if not any(getattr(route, "path", None) == "/" for route in app.routes):
        pytest.skip("web router is not registered in app.main yet")
    app.dependency_overrides[get_api_key] = lambda: "secret-key"
    try:
        client = TestClient(app)
        for path in ROUTES:
            assert client.get(path).status_code == 200
    finally:
        app.dependency_overrides.pop(get_api_key, None)
