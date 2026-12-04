"""PII masking helpers so farmer names and phone numbers never appear in logs."""

import re
from typing import Any, Iterable

_PHONE_RE = re.compile(r"(\+?91[\s-]?)?(\d{6})(\d{4})\b")


def mask_phone(phone: str) -> str:
    """Mask all but the last 4 digits of a phone number."""
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 4:
        return "****"
    return f"******{digits[-4:]}"


def mask_name(name: str) -> str:
    """Mask a person's name while preserving initials for traceability."""
    if not name:
        return ""
    parts = name.strip().split()
    return " ".join(f"{p[0]}***" if len(p) > 1 else "*" for p in parts)


def sanitize_log_text(text: str, known_names: Iterable[str] = ()) -> str:
    """Scrub phone numbers and known farmer names from log lines."""
    if not text:
        return ""
    cleaned = _PHONE_RE.sub(lambda m: f"{m.group(1) or ''}******{m.group(3)}", text)
    for name in known_names:
        if name and len(name) >= 3:
            cleaned = re.sub(re.escape(name), mask_name(name), cleaned, flags=re.IGNORECASE)
    return cleaned


def safe_log_dict(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a dict with sensitive PII fields masked."""
    out = dict(payload)
    for k in ("phone", "caller_phone", "mobile"):
        if k in out and isinstance(out[k], str):
            out[k] = mask_phone(out[k])
    for k in ("name", "farmer_name"):
        if k in out and isinstance(out[k], str):
            out[k] = mask_name(out[k])
    return out
