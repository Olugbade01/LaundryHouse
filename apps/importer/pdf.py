"""
Reading old invoice PDFs. Every invoice program lays out its PDFs differently, so this
only GUESSES a few fields to save typing. The owner always checks and completes the form.
Scanned PDFs (photos of paper) contain no text; those are typed in by hand.
"""

import hashlib
import io
import re
from datetime import date

from pypdf import PdfReader

MAX_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_PAGES = 20

PHONE = re.compile(r"(?:\+?234[\s-]?|0)[789][01](?:[\s-]?\d){8}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b|\b(\d{4})-(\d{2})-(\d{2})\b")
REFERENCE = re.compile(r"(?:invoice|inv|receipt|order)\s*(?:no\.?|number|#)?\s*[:#.]?\s*([A-Z0-9][A-Z0-9/-]{1,30})", re.I)
AMOUNT = r"(?:₦|NGN|N)?\s*([\d,]+(?:\.\d{1,2})?)"
TOTAL = re.compile(r"(?:grand\s+)?total(?:\s+amount)?\s*[:=]?\s*" + AMOUNT, re.I)
PAID = re.compile(r"(?:amount\s+paid|paid|deposit)\s*[:=]?\s*" + AMOUNT, re.I)


class PdfError(ValueError):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_text(data):
    """All the text in the PDF, page by page. Raises PdfError if it isn't a readable PDF."""
    if len(data) > MAX_BYTES:
        raise PdfError("The file is bigger than 10 MB.")
    if not data.startswith(b"%PDF-"):
        raise PdfError("This is not a PDF file.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PdfError("This PDF is password-protected. Save an unprotected copy and try again.")
        pages = reader.pages[:MAX_PAGES]
        return "\n".join((page.extract_text() or "") for page in pages).strip()
    except PdfError:
        raise
    except Exception as exc:  # pypdf raises many kinds of errors for damaged files
        raise PdfError("This PDF could not be read. It may be damaged.") from exc


def _money(raw):
    try:
        return f"{float(raw.replace(',', '')):.2f}"
    except ValueError:
        return ""


def _date(match):
    try:
        if match.group(3):  # dd/mm/yyyy (Nigerian order: day first)
            return date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        return date(int(match.group(4)), int(match.group(5)), int(match.group(6)))
    except ValueError:
        return None


def guess_fields(text):
    """Best guesses for the import form. Anything not found is simply left out."""
    found = {}
    if m := REFERENCE.search(text):
        found["old_reference"] = m.group(1)
    if m := PHONE.search(text):
        found["customer_phone"] = re.sub(r"[\s-]", "", m.group(0))
    if m := EMAIL.search(text):
        found["customer_email"] = m.group(0).lower()
    for m in DATE.finditer(text):
        if d := _date(m):
            found["original_date"] = d
            break
    if m := TOTAL.search(text):
        found["total_on_invoice"] = _money(m.group(1))
    if m := PAID.search(text):
        found["paid_before"] = _money(m.group(1))
    return found
