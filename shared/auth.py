"""Lightweight HMAC-SHA256 JWT tokens and RBAC identity representation."""

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from typing import List, Optional

from shared.config import JWT_SECRET


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


@dataclass
class UserIdentity:
    """Authenticated KisanVaani actor with role-based access attributes."""

    user_id: str
    role: str  # farmer | field_officer | expert | admin
    name: str = ""
    district: str = ""
    state: str = ""
    preferred_language: str = "en"
    domains: List[str] = field(default_factory=list)
    languages: List[str] = field(default_factory=list)


def issue_token(identity: UserIdentity, ttl_seconds: int = 86400) -> str:
    """Sign a compact JWT token for a farmer or staff member."""
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    payload_dict = {
        "sub": identity.user_id,
        "role": identity.role,
        "name": identity.name,
        "district": identity.district,
        "state": identity.state,
        "preferred_language": identity.preferred_language,
        "domains": identity.domains,
        "languages": identity.languages,
        "exp": int(time.time()) + ttl_seconds,
    }
    payload = _b64url_encode(json.dumps(payload_dict, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def verify_token(token: str) -> Optional[UserIdentity]:
    """Verify HMAC-SHA256 JWT token and return UserIdentity if valid."""
    if not token:
        return None
    parts = token.strip().split(".")
    if len(parts) != 3:
        return None
    header, payload_b64, sig_b64 = parts
    signing_input = f"{header}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception:
        return None
    if not hmac.compare_digest(expected_sig, actual_sig):
        return None
    try:
        data = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None
    if data.get("exp", 0) < int(time.time()):
        return None
    return UserIdentity(
        user_id=data["sub"],
        role=data["role"],
        name=data.get("name", ""),
        district=data.get("district", ""),
        state=data.get("state", ""),
        preferred_language=data.get("preferred_language", "en"),
        domains=list(data.get("domains") or []),
        languages=list(data.get("languages") or []),
    )
