"""OCR tests: fake vision transport, missing binary, PDFs, and synthetic receipt images
(drawn with Pillow, blurred and slightly rotated) run through the real Tesseract binary
when it is installed. All data is made up to find bugs."""

import io
import json
import shutil
import zlib
from datetime import date
from decimal import Decimal

import pytest

from app.pfa import ocr
from app.pfa.ocr import (
    TesseractEngine,
    VisionEngine,
    pdf_text_layer,
    read_receipt_image,
    validate_vision_answer,
)
from tests.pfa.test_receipts import ALTEX, KAUFLAND, LIDL, OMV, PHARMACY, RESTAURANT

TODAY = date(2026, 6, 17)
GOOD_ANSWER = {
    "seller": "OMV PETROM MARKETING SRL", "seller_tax_id": "RO11201891", "date": "2026-06-16",
    "total": 300.07, "currency": "RON", "vat_total": 52.08, "payment": "cash",
    "doc_type": "bon", "doc_number": "0457", "buyer_tax_id": None,
}


class FakeTransport:
    def __init__(self, content=None, error=None):
        self.content, self.error, self.calls = content, error, []

    async def __call__(self, url, headers, payload):
        self.calls.append((url, headers, payload))
        if self.error:
            raise self.error
        return {"choices": [{"message": {"content": self.content}}]}


def _vision(content=None, error=None):
    transport = FakeTransport(content, error)
    return VisionEngine("https://vision.example/v1/", "test-key", "test-model", transport), transport


async def test_vision_good_answer_is_validated_and_used():
    engine, transport = _vision(json.dumps(GOOD_ANSWER))
    result = await read_receipt_image(b"\x89PNG fake", "image/png", TODAY, engines=[engine])
    assert result.status == "entries"
    (entry,) = result.entries
    assert entry.amount == Decimal("300.07") and entry.date == date(2026, 6, 16)
    assert entry.vat_amount == Decimal("52.08") and entry.payment == "cash"
    assert entry.counterparty_tax_id == "RO11201891" and entry.doc_number == "0457"
    assert "fără CIF" in entry.description
    url, headers, payload = transport.calls[0]
    assert url == "https://vision.example/v1/chat/completions"
    assert headers["Authorization"] == "Bearer test-key"
    assert payload["model"] == "test-model"
    assert payload["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png")


@pytest.mark.parametrize(
    "change",
    [
        {"total": 0}, {"total": -5}, {"total": None}, {"total": "abc"}, {"total": True},
        {"total": 99999999}, {"date": "2031-01-01"}, {"date": "2010-01-01"},
        {"date": "16.06.2026"}, {"date": None}, {"currency": "XYZ"},
    ],
    ids=str,
)
async def test_vision_bad_answer_is_never_filed(change):
    engine, _ = _vision(json.dumps({**GOOD_ANSWER, **change}))
    result = await read_receipt_image(b"img", "image/jpeg", TODAY, engines=[engine])
    assert result.status == "unsure"
    assert result.question_ro and result.question_en


@pytest.mark.parametrize("content", ["", "sorry, I cannot read this", "[1, 2]", "{not json", None])
async def test_vision_non_json_is_unsure(content):
    engine, _ = _vision(content)
    result = await read_receipt_image(b"img", "image/jpeg", TODAY, engines=[engine])
    assert result.status == "unsure" and result.entries == ()


async def test_vision_transport_error_does_not_raise():
    engine, _ = _vision(error=RuntimeError("boom"))
    result = await read_receipt_image(b"img", "image/jpeg", TODAY, engines=[engine])
    assert result.status == "unsure"


def test_vision_tolerates_romanian_number_strings_and_drops_bad_fields():
    answer = {**GOOD_ANSWER, "total": "1.300,07", "vat_total": 900, "payment": "bitcoin",
              "seller_tax_id": "not a number", "buyer_tax_id": "RO 40123456"}
    result = validate_vision_answer("```json\n" + json.dumps(answer) + "\n```", TODAY)
    (entry,) = result.entries
    assert result.status == "entries" and entry.amount == Decimal("1300.07")
    assert entry.vat_amount is None and entry.payment is None
    assert entry.counterparty_tax_id is None
    assert "RO40123456" in entry.description


def test_vision_is_off_unless_all_three_variables_are_set(monkeypatch):
    for name in ("PFA_VISION_BASE_URL", "PFA_VISION_API_KEY", "PFA_VISION_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert VisionEngine.from_env() is None
    monkeypatch.setenv("PFA_VISION_BASE_URL", "https://vision.example/v1")
    monkeypatch.setenv("PFA_VISION_API_KEY", "k")
    assert VisionEngine.from_env() is None
    monkeypatch.setenv("PFA_VISION_MODEL", "m")
    assert VisionEngine.from_env() is not None
    assert len(ocr.default_engines()) == 2


async def test_missing_tesseract_binary_asks_user_to_type():
    engine = TesseractEngine(binary="tesseract-that-is-not-installed")
    assert not engine.available()
    result = await read_receipt_image(b"img", "image/jpeg", TODAY, engines=[engine])
    assert result.status == "unsure" and result.entries == ()
    assert "suma" in result.question_ro and "amount" in result.question_en


async def test_empty_and_oversized_input():
    assert (await read_receipt_image(b"", "image/jpeg", TODAY)).status == "unsure"
    big = b"x" * (21 * 1024 * 1024)
    assert (await read_receipt_image(big, "image/jpeg", TODAY, engines=[])).status == "unsure"


async def test_tesseract_first_then_vision_only_if_needed():
    class Fixed:
        def __init__(self, result):
            self.result, self.calls = result, 0

        async def read(self, image_bytes, mime, today):
            self.calls += 1
            return self.result

    good = validate_vision_answer(json.dumps(GOOD_ANSWER), TODAY)
    first, second = Fixed(good), Fixed(good)
    await read_receipt_image(b"img", "image/png", TODAY, engines=[first, second])
    assert (first.calls, second.calls) == (1, 0)
    first, second = Fixed(None), Fixed(good)
    result = await read_receipt_image(b"img", "image/png", TODAY, engines=[first, second])
    assert result.status == "entries" and second.calls == 1


# ---------------------------------------------------------------- PDF
def _pdf(text: str, compress: bool) -> bytes:
    ops = ["BT", "/F1 10 Tf", "40 800 Td", "12 TL"]
    for line in text.splitlines():
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"({escaped}) Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    extra = b""
    if compress:
        stream, extra = zlib.compress(stream), b" /Filter /FlateDecode"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>"),
        b"<< /Length " + str(len(stream)).encode() + extra + b" >>\nstream\n" + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(str(number).encode() + b" 0 obj\n" + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 " + str(len(objects) + 1).encode() + b"\n0000000000 65535 f \n")
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(b"trailer\n<< /Size " + str(len(objects) + 1).encode() + b" /Root 1 0 R >>\n")
    out.write(b"startxref\n" + str(xref).encode() + b"\n%%EOF\n")
    return out.getvalue()


INVOICE_TEXT = """FACTURA FISCALA
Seria WEB nr. 0045
Data emiterii: 10.06.2026
Furnizor: WEB STUDIO SRL
CIF: RO30111222
Client: POPESCU ION PFA
Gazduire web iunie 100,00
TVA 21%: 21,00
Total de plata: 121,00 Lei
"""


@pytest.mark.parametrize("compress", [False, True])
def test_pdf_text_layer_stdlib(compress):
    text = pdf_text_layer(_pdf(INVOICE_TEXT, compress))
    assert "Total de plata: 121,00 Lei" in text
    assert text.count("\n") >= 8


@pytest.mark.parametrize("compress", [False, True])
async def test_pdf_invoice_is_read(compress, monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: None)  # force the stdlib path
    result = await read_receipt_image(_pdf(INVOICE_TEXT, compress), "application/pdf", TODAY)
    assert result.status == "entries"
    (entry,) = result.entries
    assert entry.amount == Decimal("121.00") and entry.date == date(2026, 6, 10)
    assert entry.doc_type == "factura" and entry.doc_number == "WEB 0045"
    assert entry.vat_amount == Decimal("21.00")


async def test_pdf_with_pdftotext_when_installed():
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext not installed")
    result = await read_receipt_image(_pdf(INVOICE_TEXT, True), "application/octet-stream", TODAY)
    assert result.status == "entries" and result.entries[0].amount == Decimal("121.00")


async def test_pdf_without_text_layer_is_unsure():
    result = await read_receipt_image(_pdf("", False), "application/pdf", TODAY)
    assert result.status == "unsure" and result.entries == ()
    assert (await read_receipt_image(b"%PDF-1.4 broken", "application/pdf", TODAY)).status == "unsure"


# ---------------------------------------------------------------- synthetic images
SYNTHETIC = [
    ("lidl", LIDL, "66.47", date(2026, 6, 15)),
    ("omv", OMV, "300.07", date(2026, 6, 17)),
    ("restaurant", RESTAURANT.replace("T0TAL", "TOTAL"), "62.00", date(2026, 6, 12)),
    ("altex", ALTEX.replace("9O", "90"), "1299.90", date(2026, 6, 5)),
    ("kaufland", KAUFLAND, "34.99", date(2026, 6, 3)),
    ("pharmacy", PHARMACY, "28.80", date(2026, 6, 8)),
]


def render_receipt(text: str, angle: float, blur: float, scale: int = 26) -> bytes:
    """Draw a receipt as a slightly rotated, blurred PNG (Pillow is a test-only dependency)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    font = None
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    ):
        try:
            font = ImageFont.truetype(path, scale)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default(size=scale)
    lines = text.splitlines()
    width = int(max(font.getlength(line) for line in lines)) + 80
    height = len(lines) * (scale + 10) + 80
    image = Image.new("L", (width, height), 250)
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(lines):
        draw.text((40, 40 + row * (scale + 10)), line, fill=25, font=font)
    image = image.rotate(angle, expand=True, fillcolor=250, resample=Image.Resampling.BICUBIC)
    image = image.filter(ImageFilter.GaussianBlur(blur))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


async def test_synthetic_receipt_images_end_to_end(capsys):
    pytest.importorskip("PIL")
    engine = TesseractEngine()
    if not engine.available():
        pytest.skip("tesseract not installed")
    right, wrong_amount, details = 0, 0, []
    for index, (name, text, total, when) in enumerate(SYNTHETIC):
        image = render_receipt(text, angle=(-1.5, 1.0, 2.0)[index % 3], blur=(0.6, 0.9, 1.2)[index % 3])
        result = await read_receipt_image(image, "image/png", TODAY, engines=[engine])
        entry = result.entries[0] if result.entries else None
        ok = (result.status == "entries" and entry.amount == Decimal(total) and entry.date == when)
        right += ok
        if result.status == "entries" and entry.amount != Decimal(total):
            wrong_amount += 1
        details.append(f"{name}: {result.status} {entry.amount if entry else None}")
    with capsys.disabled():
        print(f"\nsynthetic receipt images read right: {right}/{len(SYNTHETIC)} {details}")
    assert wrong_amount == 0  # a wrong total must never be filed as certain
    assert right >= len(SYNTHETIC) // 2
