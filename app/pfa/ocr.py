"""Receipt images and PDFs -> ``ReadResult``.

Two engines behind one small interface:

- ``TesseractEngine``: the local ``tesseract`` binary with the Romanian language data
  (``apt-get install tesseract-ocr tesseract-ocr-ron``). Nothing leaves the machine.
- ``VisionEngine``: an optional vision model behind an OpenAI-compatible chat endpoint,
  used only when ``PFA_VISION_BASE_URL``, ``PFA_VISION_API_KEY`` and ``PFA_VISION_MODEL``
  are all set. Its JSON answer is validated strictly before anything is trusted.

``read_receipt_image`` never raises: when nothing can read the document it returns
``unsure`` with a question asking the user to type the amount.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import tempfile
import zlib
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from app.pfa.receipts import names_ron_explicitly, read_receipt_text
from app.pfa.types import Entry, ReadResult

_Q_TYPE = (
    "Nu am putut citi documentul. Scrie, te rog, suma, data și ce ai plătit.",
    "I could not read this document. Please type the amount, the date and what it was for.",
)
_UNREADABLE = ReadResult(status="unsure", question_ro=_Q_TYPE[0], question_en=_Q_TYPE[1])
_SUFFIX = {
    "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png", "image/webp": ".webp",
    "image/tiff": ".tif", "image/bmp": ".bmp", "image/gif": ".gif",
}
_MAX_BYTES = 20 * 1024 * 1024
_CENT = Decimal("0.01")

PostJson = Callable[[str, dict[str, str], dict[str, Any]], Awaitable[dict[str, Any]]]


class ReceiptEngine(Protocol):
    """Reads one image. ``None`` means "this engine is not available or failed"."""

    async def read(self, image_bytes: bytes, mime: str, today: date) -> ReadResult | None: ...


# ---------------------------------------------------------------- Tesseract
class TesseractEngine:
    def __init__(self, binary: str = "tesseract", languages: str = "ron+eng",
                 timeout: float = 25.0, page_modes: tuple[int, ...] = (6, 4)) -> None:
        self.binary = binary
        self.languages = languages
        self.timeout = timeout
        self.page_modes = page_modes

    def available(self) -> bool:
        return shutil.which(self.binary) is not None

    async def text(self, image_bytes: bytes, mime: str, page_mode: int = 6) -> str | None:
        """OCR text, or ``None`` when the binary is missing, fails or times out."""
        if not self.available():
            return None
        suffix = _SUFFIX.get((mime or "").lower().split(";")[0].strip(), ".img")
        path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
                handle.write(image_bytes)
                path = handle.name
            for languages in (self.languages, "eng"):
                proc = await asyncio.create_subprocess_exec(
                    self.binary, path, "stdout", "-l", languages, "--psm", str(page_mode),
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                try:
                    out, _ = await asyncio.wait_for(proc.communicate(), timeout=self.timeout)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
                    return None
                if proc.returncode == 0:
                    return out.decode("utf-8", errors="replace")
            return None
        except (OSError, ValueError):
            return None
        finally:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass

    async def read(self, image_bytes: bytes, mime: str, today: date) -> ReadResult | None:
        best: ReadResult | None = None
        for mode in self.page_modes:
            text = await self.text(image_bytes, mime, mode)
            if text is None:
                return best
            result = read_receipt_text(text, today)
            if result.status == "entries":
                return result
            if best is None or (result.entries and not best.entries):
                best = result
        return best


# ---------------------------------------------------------------- vision model
_PROMPT = (
    "You read one Romanian receipt (bon fiscal) or invoice (factură) from an image. "
    "Answer with one JSON object only, with exactly these keys: "
    '"seller" (string or null), "seller_tax_id" (CIF/CUI as printed, string or null), '
    '"date" (document date as YYYY-MM-DD or null), "total" (number: the TOTAL paid, VAT '
    "included; not the subtotal, not the change, not the cash handed over; null if "
    'unreadable), "currency" (as printed: "lei" when the document only says lei, otherwise '
    'the ISO code it names, such as "RON", "MDL" or "EUR"), "vat_total" (number or null), '
    '"payment" ("cash", "bank" or null), "doc_type" ("bon", "factura" or "chitanta"), '
    '"doc_number" (string or null), "buyer_tax_id" (the buyer fiscal code if printed, else '
    "null). Use null for anything you cannot read. Never guess a digit."
)
_CURRENCIES = {"RON", "EUR", "USD", "GBP", "MDL", "HUF", "CHF", "BGN", "PLN", "CZK"}
_DOC_TYPES = {"bon", "factura", "chitanta"}
_TAX_ID = re.compile(r"(?:RO)?\d{2,10}")


async def _httpx_post(url: str, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
    import httpx

    async with httpx.AsyncClient(timeout=45.0) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        return response.json()


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.strip().replace(" ", "")
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{1,2}", value):
            value = value.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"\d+,\d{1,2}", value):
            value = value.replace(",", ".")
        if not re.fullmatch(r"\d+(?:\.\d+)?", value):
            return None
    elif not isinstance(value, int | float):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _text(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit] or None


def validate_vision_answer(content: str, today: date) -> ReadResult:
    """Turn the model's answer into a result, trusting nothing that fails a check."""
    try:
        match = re.search(r"\{.*\}", content or "", re.DOTALL)
        data = json.loads(match.group(0)) if match else None
    except (ValueError, TypeError):
        data = None
    if not isinstance(data, dict):
        return _UNREADABLE

    total = _decimal(data.get("total"))
    if total is not None and not (0 < total < Decimal(10000000)):
        total = None
    when = None
    raw_date = data.get("date")
    if isinstance(raw_date, str):
        try:
            when = date.fromisoformat(raw_date.strip()[:10])
        except ValueError:
            when = None
    if when is not None and not (today - timedelta(days=6 * 366) <= when <= today + timedelta(1)):
        when = None

    currency = data.get("currency")
    currency = currency.strip().upper() if isinstance(currency, str) else "RON"
    if currency in ("LEI", ""):
        currency = "RON"
    currency_ok = currency in _CURRENCIES
    vat = _decimal(data.get("vat_total"))
    if vat is not None and (total is None or not (0 < vat <= total * Decimal("0.30"))):
        vat = None
    payment = data.get("payment") if data.get("payment") in ("cash", "bank") else None
    doc_type = data.get("doc_type") if data.get("doc_type") in _DOC_TYPES else "bon"
    seller = _text(data.get("seller"), 80)

    def tax_id(key: str) -> str | None:
        value = _text(data.get(key), 20)
        value = re.sub(r"[\s.]", "", value).upper() if value else None
        return value if value and _TAX_ID.fullmatch(value) else None

    buyer = tax_id("buyer_tax_id")
    label = {"bon": "Bon", "factura": "Factură", "chitanta": "Chitanță"}[doc_type]
    description = f"{label} {seller}" if seller else label
    if doc_type == "bon":
        if buyer:
            description += f" (CIF cumpărător pe bon: {buyer})"
        else:
            description += " (bon fără CIF-ul cumpărătorului)"
    ok = total is not None and when is not None and currency_ok
    entries: tuple[Entry, ...] = ()
    if total is not None:
        entries = (
            Entry(
                kind="expense",
                amount=total.quantize(_CENT),
                currency=currency if currency_ok else "RON",
                date=when,
                description=description,
                counterparty=seller,
                counterparty_tax_id=tax_id("seller_tax_id"),
                payment=payment,
                doc_type=doc_type,
                doc_number=_text(data.get("doc_number"), 40),
                vat_amount=vat.quantize(_CENT) if vat is not None else None,
                confidence=Decimal("0.750") if ok else Decimal("0.400"),
                raw=(content or "")[:4000],
            ),
        )
    if ok:
        return ReadResult(status="entries", entries=entries)
    return ReadResult(
        status="unsure", entries=entries, question_ro=_Q_TYPE[0], question_en=_Q_TYPE[1]
    )


class VisionEngine:
    def __init__(self, base_url: str, api_key: str, model: str,
                 post: PostJson | None = None) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.model = model
        self._post = post or _httpx_post

    @classmethod
    def from_env(cls, post: PostJson | None = None) -> VisionEngine | None:
        """The engine, or ``None`` unless all three environment variables are set."""
        base_url = os.environ.get("PFA_VISION_BASE_URL", "").strip()
        api_key = os.environ.get("PFA_VISION_API_KEY", "").strip()
        model = os.environ.get("PFA_VISION_MODEL", "").strip()
        if not (base_url and api_key and model):
            return None
        return cls(base_url, api_key, model, post)

    async def read(self, image_bytes: bytes, mime: str, today: date) -> ReadResult | None:
        data_url = f"data:{mime or 'image/jpeg'};base64," + base64.b64encode(image_bytes).decode()
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": _PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": "Read this document."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ]},
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            answer = await self._post(self.url, headers, payload)
            content = answer["choices"][0]["message"]["content"]
        except Exception:  # noqa: BLE001 - any transport or shape error means "no answer"
            return None
        if isinstance(content, list):  # some servers return content parts
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        if not isinstance(content, str):
            return None
        return validate_vision_answer(content, today)


# ---------------------------------------------------------------- PDF text layer
_PDF_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
_PDF_TEXT_OP = re.compile(rb"\[((?:[^\[\]\\]|\\.)*)\]\s*TJ|\(((?:[^()\\]|\\.)*)\)\s*(?:Tj|'|\")")
_PDF_STRING = re.compile(rb"\(((?:[^()\\]|\\.)*)\)")
_PDF_ESCAPE = re.compile(rb"\\([nrtbf()\\]|[0-7]{1,3})")
_PDF_NEWLINE = re.compile(rb"(?<![A-Za-z])(?:T\*|Td|TD|ET|')(?![A-Za-z])")


def _pdf_unescape(raw: bytes) -> str:
    def repl(m: re.Match[bytes]) -> bytes:
        code = m.group(1)
        if code[:1].isdigit():
            return bytes([int(code, 8) & 0xFF])
        return {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}.get(code, code)

    return _PDF_ESCAPE.sub(repl, raw).decode("latin-1")


def pdf_text_layer(pdf_bytes: bytes) -> str:
    """Text from simple PDFs (plain or Flate streams, single-byte fonts), standard library only.

    PDFs that use composite fonts or other filters give little or nothing; the caller then
    treats the document as unreadable rather than guessing.
    """
    lines: list[str] = []
    for m in _PDF_STREAM.finditer(pdf_bytes):
        data = m.group(1)
        try:
            data = zlib.decompress(data)
        except zlib.error:
            pass
        if b"BT" not in data:
            continue
        current: list[str] = []
        pos = 0
        for op in _PDF_TEXT_OP.finditer(data):
            if _PDF_NEWLINE.search(data, pos, op.start()) and current:
                lines.append("".join(current))
                current = []
            pos = op.end()
            if op.group(1) is not None:
                current.append("".join(_pdf_unescape(s) for s in _PDF_STRING.findall(op.group(1))))
            else:
                current.append(_pdf_unescape(op.group(2)))
        if current:
            lines.append("".join(current))
    return "\n".join(line for line in lines if line.strip())


async def _pdftotext(pdf_bytes: bytes, timeout: float = 20.0) -> str | None:
    """Use poppler's ``pdftotext`` when it is installed; ``None`` otherwise."""
    binary = shutil.which("pdftotext")
    if binary is None:
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            binary, "-layout", "-enc", "UTF-8", "-", "-",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(pdf_bytes), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return None
        return out.decode("utf-8", errors="replace") if proc.returncode == 0 else None
    except (OSError, ValueError):
        return None


async def _read_pdf(pdf_bytes: bytes, today: date) -> ReadResult:
    text = await _pdftotext(pdf_bytes)
    if not text or len(re.findall(r"\w", text)) < 20:
        text = pdf_text_layer(pdf_bytes)
    if len(re.findall(r"\w", text or "")) < 20:
        return _UNREADABLE  # scanned PDF without a text layer
    return read_receipt_text(text, today)


# ---------------------------------------------------------------- entry point
def default_engines() -> list[ReceiptEngine]:
    engines: list[ReceiptEngine] = [TesseractEngine()]
    vision = VisionEngine.from_env()
    if vision is not None:
        engines.append(vision)
    return engines


async def read_receipt_image(
    image_bytes: bytes,
    mime: str,
    today: date,
    engines: list[ReceiptEngine] | None = None,
    lei_means: str = "RON",
) -> ReadResult:
    """Read a photographed receipt, an invoice image or a PDF. Never raises.

    ``lei_means`` is the currency of a receipt printed in "lei" for this user ("RON" for
    Romania, "MDL" for Moldova). The receipt readers report lei as RON; for another
    meaning the entries are relabelled here, except a document whose own text says "RON"
    or "lei românești": that one stays in RON and the caller converts it.
    A vision model is asked for the currency as printed: its "lei" is relabelled, its
    explicit "RON" stays RON.
    """
    result = await _read_receipt_image(image_bytes, mime, today, engines)
    wanted = (lei_means or "RON").strip().upper()
    if wanted == "RON" or not result.entries:
        return result
    entries = tuple(
        replace(entry, currency=wanted)
        if entry.currency == "RON" and not _text_says_ron(entry.raw)
        else entry
        for entry in result.entries
    )
    return replace(result, entries=entries)


def _text_says_ron(raw: str) -> bool:
    """The document itself names RON: in its OCR text, or as the currency a vision model
    read from it (the model answers "lei" for a document that only says lei)."""
    text = (raw or "").lstrip()
    if not text:
        return False
    if not text.startswith("{"):
        return names_ron_explicitly(text)
    try:
        answer = json.loads(text)
    except ValueError:
        return False
    currency = answer.get("currency") if isinstance(answer, dict) else None
    return isinstance(currency, str) and names_ron_explicitly(currency)


async def _read_receipt_image(
    image_bytes: bytes,
    mime: str,
    today: date,
    engines: list[ReceiptEngine] | None = None,
) -> ReadResult:
    try:
        if not image_bytes or len(image_bytes) > _MAX_BYTES:
            return _UNREADABLE
        kind = (mime or "").lower()
        if "pdf" in kind or image_bytes[:5] == b"%PDF-":
            return await _read_pdf(image_bytes, today)
        best: ReadResult | None = None
        for engine in engines if engines is not None else default_engines():
            try:
                result = await engine.read(image_bytes, mime, today)
            except Exception:  # noqa: BLE001 - one engine failing must not stop the next
                result = None
            if result is None:
                continue
            if result.status == "entries":
                return result
            if best is None or (result.entries and not best.entries):
                best = result
        return best or _UNREADABLE
    except Exception:  # noqa: BLE001 - contract: never raise
        return _UNREADABLE
