"""Dependency-free shared sensitive text policy for backend and scratch child."""
from __future__ import annotations
import re

SECRET = re.compile(r"(?iu)\b(?:otp|password|passcode|cvv|cvc|private key|api[ _-]?key|bank account|card number|seed phrase|verification code|upi pin|credentials)\b|ओटीपी|पासवर्ड|पिन|\b(?:\d[ -]?){9,}\b")

def safe_text(text: str, *, allow_id: bool=False) -> str:
    text = text.strip()
    if any(0xD800 <= ord(ch) <= 0xDFFF or (ord(ch)<32 and ch not in "\n\r\t") or ord(ch)==127 for ch in text):
        raise ValueError("Invalid text characters")
    if not text or len(text) > 2000 or (not allow_id and SECRET.search(text)) or (not allow_id and re.search(r"(?<!\d)(?:\d[ -]?){4,}(?!\d)", text)):
        raise ValueError("Empty, oversized or potentially sensitive text; do not store credentials.")
    return text

def exact_text(text):
    if (len(text) > 120 or text != text.strip() or not text
            or any(not ch.isprintable() for ch in text)):
        raise ValueError("Use exact, non-sensitive, single-line sample text.")
    if safe_text(text) != text:
        raise ValueError("Use exact, non-sensitive, single-line sample text.")
    return text
