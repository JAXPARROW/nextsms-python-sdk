"""
Local SMS part counting (no API call), following GSM 03.38.

A GSM-7 SMS holds 160 characters, or 153 per part when split; characters of
the GSM extension table (``^{}\\[~]|€`` and form feed) take two. Any other
character (emoji, most non-Latin letters, curly quotes) switches the whole
message to Unicode (UCS-2): 70 characters, or 67 per part. NextSMS rejects
texts longer than 15 GSM parts or 10 Unicode parts.
"""

from typing import NamedTuple

_GSM_BASIC = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
_GSM_EXTENDED = set("^{}\\[~]|€\f")

MAX_GSM_PARTS = 15
MAX_UNICODE_PARTS = 10


class SMSCount(NamedTuple):
    parts: int
    chars: int  # length in encoding units (GSM: extension chars count 2)
    encoding: str  # "GSM" or "UNICODE"


def is_gsm(text: str) -> bool:
    return all(c in _GSM_BASIC or c in _GSM_EXTENDED for c in text)


def count_parts(text: str) -> SMSCount:
    """Number of SMS parts ``text`` is billed as."""
    text = text or ""
    if is_gsm(text):
        units = sum(2 if c in _GSM_EXTENDED else 1 for c in text)
        single, multi, enc = 160, 153, "GSM"
    else:
        # UCS-2: characters outside the BMP (most emoji) take two units.
        units = sum(2 if ord(c) > 0xFFFF else 1 for c in text)
        single, multi, enc = 70, 67, "UNICODE"
    if units <= single:
        parts = 1 if units else 0
    else:
        parts = -(-units // multi)
    return SMSCount(parts=parts, chars=units, encoding=enc)


def too_long(text: str) -> bool:
    c = count_parts(text)
    limit = MAX_GSM_PARTS if c.encoding == "GSM" else MAX_UNICODE_PARTS
    return c.parts > limit
