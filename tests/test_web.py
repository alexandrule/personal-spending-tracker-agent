import re
from decimal import ROUND_HALF_UP, Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import web

BOT = "contabot_test_bot"

ROUTES = {
    "/": "ro",
    "/en": "en",
    "/md": "ro",
    "/md/en": "en",
    "/confidentialitate": "ro",
    "/privacy": "en",
    "/termeni": "ro",
    "/terms": "en",
}
LANDING = ["/", "/en", "/md", "/md/en"]
MD_LANDING = ["/md", "/md/en"]
# Each landing page and the same page for the other country.
COUNTRY_SWITCH = {"/": "/md", "/en": "/md/en", "/md": "/", "/md/en": "/en"}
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
        "[LEGEA MOLDOVEI PRIVIND PROTECȚIA DATELOR]",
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
        "[MOLDOVAN DATA-PROTECTION LAW]",
    },
}

LEGAL_PLACEHOLDERS_BEFORE_MOLDOVA = {
    name for names in LEGAL_PLACEHOLDERS.values() for name in names if "MOLDOV" not in name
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

    app.dependency_overrides[get_api_key] = lambda: "secret-key"
    try:
        client = TestClient(app)
        for path in ROUTES:
            assert client.get(path).status_code == 200
    finally:
        app.dependency_overrides.pop(get_api_key, None)


# --- Republic of Moldova ---------------------------------------------------------------


def test_moldovan_landing_copy_in_romanian(web_client: TestClient) -> None:
    text = visible_text(web_client.get("/md").text)

    assert "Deschide în Telegram" in text
    assert "Republica Moldova" in text
    for word in ("antreprenor independent", "SFS", "CNAS", "AOAM", "BNM", "CET18", "lei"):
        assert word in text, word
    for form in ("activitate independentă", "patentă", "întreprinzător individual"):
        assert form in text, form
    assert "Jurnal de încasări și plăți" in text
    assert "/registru" in text and "/scadente" in text and "/export" in text
    assert "/datele_mele" in text and "/sterge_cont" in text
    assert "14 zile gratuit" in text
    assert not re.search("[şţŞŢ]", text)
    # Nothing Romanian-only is promised to a Moldovan visitor.
    for word in ("PFA", "Declarația Unică", "CASS", "ANAF", "49 lei"):
        assert word not in text, word


def test_moldovan_landing_copy_in_english(web_client: TestClient) -> None:
    text = visible_text(web_client.get("/md/en").text)

    assert "Open in Telegram" in text
    assert "Republic of Moldova" in text
    assert "independent entrepreneur" in text and "antreprenor independent" in text
    assert "National Bank of Moldova" in text
    assert "14 days free" in text
    assert "Deschide în Telegram" not in text
    for word in ("PFA", "Declarația Unică", "49 lei"):
        assert word not in text, word


def test_moldovan_landing_states_the_honest_limits(web_client: TestClient) -> None:
    ro = visible_text(web_client.get("/md").text)
    en = visible_text(web_client.get("/md/en").text)

    assert "Nu este contabil și nici consultant fiscal" in ro
    assert "este o estimare, nu un sfat fiscal" in ro
    assert "Suma din avizul de plată este cea care contează" in ro
    assert "Regulile marcate „de verificat” nu sunt încă confirmate" in ro
    assert "Verifică cifrele înainte să plătești sau să depui" in ro
    assert "evidență de lucru, nu un formular oficial" in ro
    assert "not an accountant or a tax adviser" in en
    assert "an estimate, not tax advice" in en
    assert "payment notice is the one that counts" in en
    assert "are not confirmed yet" in en
    assert "a working record, not an official form" in en


def test_moldovan_chat_example_uses_the_bot_wording(web_client: TestClient) -> None:
    ro = visible_text(web_client.get("/md").text)
    en = visible_text(web_client.get("/md/en").text)

    assert "am primit 500 EUR de la Acme prin Payoneer" in ro
    assert "Trecut în registru:" in ro and "Curs oficial BNM din ziua operațiunii" in ro
    assert "estimare, de verificat înainte de plată sau depunere" in ro
    assert "Impozit unic, de la începutul anului" in ro
    assert "received 500 EUR from Acme via Payoneer" in en
    assert "an estimate, check before paying or filing" in en
    assert "Single tax, year to date" in en


def test_moldovan_example_figures_follow_the_rules_data(web_client: TestClient) -> None:
    """The example states a rate and a ceiling: both must be unflagged in the rules data."""
    from app.pfa.md.rules import load_rules

    rules = load_rules(2026)
    rate, ceiling = rules.rule("antreprenor.rate"), rules.rule("antreprenor.ceiling")
    assert not rate.needs_review and not ceiling.needs_review
    assert rate.number == Decimal("0.15") and ceiling.number == Decimal(1200000)

    income = (Decimal(500) * Decimal("20.0250")).quantize(Decimal("0.01"))
    tax = (income * rate.number).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    left = ceiling.number - income
    assert (income, tax, left) == (Decimal("10012.50"), Decimal("1501.88"), Decimal("1189987.50"))

    ro = visible_text(web_client.get("/md").text)
    en = visible_text(web_client.get("/md/en").text)
    for figure in ("10.012,50 lei", "1.501,88 lei", "1.200.000,00 lei", "1.189.987,50 lei"):
        assert figure in ro, figure
    for figure in ("10,012.50 MDL", "1,501.88 MDL", "1,200,000.00 MDL", "1,189,987.50 MDL"):
        assert figure in en, figure
    # The only other rate on the Moldovan pages is the IT Park single tax, also from the data.
    park = rules.rule("rezident_it_park.rate")
    assert not park.needs_review and park.number == Decimal("0.07")
    for text in (ro, en):
        assert set(re.findall(r"\d+(?:[.,]\d+)?\s?%", text)) == {"15%", "7%"}


def test_moldovan_landing_covers_it_park_residents(web_client: TestClient) -> None:
    ro = visible_text(web_client.get("/md").text)
    en = visible_text(web_client.get("/md/en").text)

    assert ro.count("Moldova IT Park") >= 4 and en.count("Moldova IT Park") >= 4
    assert "7% din venitul din vânzări față de minimul pe angajat" in ro
    assert "nu se numără a doua oară" in ro and "dividendele sunt ținute separat" in ro
    assert "nu ține contabilitatea societății și nu depune IU17" in ro
    assert "7% of sales revenue against the minimum per employee" in en
    assert "is not counted twice" in en and "dividends are kept apart" in en
    assert "does not keep the company's accounting or file the IU17 return" in en
    # The terms say the same to a resident company, in both languages.
    assert "nu ține contabilitatea societății și nu depune IU17" in visible_text(
        web_client.get("/termeni").text
    )
    assert "does not keep the company's accounting or file the IU17 return" in visible_text(
        web_client.get("/terms").text
    )


@pytest.mark.parametrize("path", ROUTES)
def test_pages_show_no_internal_tags(web_client: TestClient, path: str) -> None:
    html = web_client.get(path).text
    text = visible_text(html)

    assert not re.search(r"\[(?:C1|C2|UNCONFIRMED)\]", html)
    assert not re.search(r"\b(?:C1|C2|UNCONFIRMED)\b", text)
    assert "neconfirmat (null)" not in text


@pytest.mark.parametrize("path", MD_LANDING)
def test_moldovan_price_is_in_telegram_stars_from_the_setting(
    web_client: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    from app.core.config import get_settings

    default = get_settings().pfa_price_stars
    assert web.price_stars() == default
    text = visible_text(web_client.get(path).text)
    assert f"{default} Telegram Stars" in text
    assert f'<p class="price-big">{default} <small>Telegram Stars' in web_client.get(path).text
    assert "MDL a month" not in text and "MDL pe lună" not in text

    monkeypatch.setattr(web, "price_stars", lambda: 777)

    text = visible_text(web_client.get(path).text)
    assert "777 Telegram Stars" in text
    assert f"{default} Telegram Stars" not in text


def test_terms_state_the_moldovan_price_in_stars(
    web_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web, "price_stars", lambda: 777)

    assert "777 Telegram Stars pe lună" in visible_text(web_client.get("/termeni").text)
    assert "777 Telegram Stars a month" in visible_text(web_client.get("/terms").text)


def test_display_name_is_per_country(
    web_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert web.display_name("ro") == web.PRODUCT_NAME
    assert web.display_name("md") == web.COUNTRY_DISPLAY_NAMES["md"]
    assert "PFA" not in web.display_name("md")
    for path in MD_LANDING:
        html = web_client.get(path).text
        assert f"<title>{web.display_name('md')}:" in html
        assert web.PRODUCT_NAME not in html
    for path in ("/", "/en"):
        assert f"<title>{web.PRODUCT_NAME}:" in web_client.get(path).text

    # PRODUCT_NAME stays the single constant: without a mapping every page follows it.
    monkeypatch.setattr(web, "PRODUCT_NAME", "Alt Nume")
    monkeypatch.setattr(web, "COUNTRY_DISPLAY_NAMES", {})

    for path in ROUTES:
        assert "Alt Nume" in web_client.get(path).text
        assert "Registru PFA" not in web_client.get(path).text


@pytest.mark.parametrize(("path", "other"), COUNTRY_SWITCH.items())
def test_landing_pages_switch_between_the_two_countries(
    web_client: TestClient, path: str, other: str
) -> None:
    html = web_client.get(path).text
    switches = re.findall(r'<nav class="country"[^>]*>(.*?)</nav>', html, flags=re.DOTALL)

    # One in the header and one in the footer; each marks this country and links to the other.
    assert len(switches) == 2
    for switch in switches:
        assert re.findall(r'href="([^"]*)"', switch) == [other]
        assert switch.count('aria-current="true"') == 1
        current = re.search(r'<span aria-current="true">([^<]*)</span>', switch)
        assert current is not None
        assert ("Moldova" in current.group(1)) == path.startswith("/md")
        # Romania first, Moldova second, on every page.
        names = re.findall(r">([^<>]*(?:Rom[aâ]nia|Moldova)[^<>]*)<", switch)
        assert len(names) == 2 and "Rom" in names[0] and "Moldova" in names[1]
    # The page of the other country links back to this one, in the same language.
    assert f'href="{path}"' in web_client.get(other).text
    assert ROUTES[path] == ROUTES[other]


@pytest.mark.parametrize("path", LEGAL)
def test_legal_pages_read_correctly_for_a_moldovan_visitor(
    web_client: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    html = web_client.get(path).text
    text = visible_text(html)
    ro = ROUTES[path] == "ro"

    assert (
        "România și din Republica Moldova" if ro else "Romania and in the Republic of Moldova"
    ) in text
    assert (
        "Utilizatorii din Republica Moldova" if ro else "Users in the Republic of Moldova"
    ) in text
    assert f'href="{"/md" if ro else "/md/en"}"' in html
    assert web.display_name("md") in text
    # The Moldovan section carries its own draft notice, under the same switch.
    assert html.count('class="draft"') == 2
    assert (
        "Ciornă pentru Republica Moldova" if ro else "Draft for the Republic of Moldova"
    ) in text
    if path in ("/confidentialitate", "/privacy"):
        assert "CNPDCP" in text
        placeholder = LEGAL_PLACEHOLDERS[ROUTES[path]] - LEGAL_PLACEHOLDERS_BEFORE_MOLDOVA
        assert len(placeholder) == 1 and placeholder.pop() in text
    else:
        assert "Telegram Stars" in text and "SFS" in text
        assert ("lei românești" if ro else "Romanian lei") in text

    monkeypatch.setattr(web, "SHOW_LEGAL_DRAFT_NOTICE", False)

    assert 'class="draft"' not in web_client.get(path).text


@pytest.mark.parametrize("path", ROUTES)
def test_pages_have_no_javascript(web_client: TestClient, path: str) -> None:
    html = web_client.get(path).text

    assert "<script" not in html.lower()
    assert "javascript:" not in html.lower()
    assert not re.search(r"<[^>]+\son[a-z]+\s*=", html)
    assert "script-src" not in web_client.get(path).headers["content-security-policy"]


@pytest.mark.parametrize("path", ROUTES)
def test_links_inside_a_page_point_to_something(web_client: TestClient, path: str) -> None:
    html = web_client.get(path).text
    ids = set(re.findall(r'\sid="([^"]+)"', html))

    for target in re.findall(r'href="#([^"]*)"', html):
        assert target in ids, f"{path} links to missing #{target}"
    for labelled in re.findall(r'aria-labelledby="([^"]+)"', html):
        assert labelled in ids, f"{path} is labelled by missing #{labelled}"
    assert len(re.findall(r'\sid="([^"]+)"', html)) == len(ids)
    for href in re.findall(r'href="([^"]*)"', html):
        assert href.startswith(("/", "#", "https://t.me/", "data:")), href
