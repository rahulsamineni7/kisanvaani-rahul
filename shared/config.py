"""Centralized runtime configuration and fixed evaluation clock."""

import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from dotenv import load_dotenv

# Resolve repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env", override=False)

IST = timezone(timedelta(hours=5, minutes=30))


def get_fixed_now() -> datetime:
    """Return the configured 'now' timestamp (defaults to 2026-12-01T21:30:00+05:30)."""
    raw = os.environ.get("FIXED_NOW", "2026-12-01T21:30:00+05:30").strip()
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt


def get_today_str() -> str:
    """Return YYYY-MM-DD for the fixed evaluation date."""
    return get_fixed_now().strftime("%Y-%m-%d")


def get_data_pack_dir() -> Path:
    """Locate the bundled kisanvaani-data-pack directory."""
    env_dir = os.environ.get("DATA_PACK_DIR")
    if env_dir:
        p = Path(env_dir)
        if not p.is_absolute():
            p = REPO_ROOT / p
        if p.exists():
            return p
    return REPO_ROOT / "data" / "kisanvaani-data-pack"


SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY", "").strip()
SARVAM_BASE_URL = "https://api.sarvam.ai"
SARVAM_LLM_MODEL = os.environ.get("SARVAM_LLM_MODEL", "sarvam-105b-conversations").strip()
SARVAM_REASONING_MODEL = os.environ.get("SARVAM_REASONING_MODEL", "sarvam-105b").strip()
SARVAM_STT_MODEL = os.environ.get("SARVAM_STT_MODEL", "saaras:v4").strip()
SARVAM_TTS_MODEL = os.environ.get("SARVAM_TTS_MODEL", "bulbul:v4-flash").strip()

JWT_SECRET = os.environ.get("JWT_SECRET", "kisanvaani-dev-secret-change-in-prod").strip()

DATA_SERVICE_URL = os.environ.get("DATA_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
KNOWLEDGE_SERVICE_URL = os.environ.get("KNOWLEDGE_SERVICE_URL", "http://127.0.0.1:8002").rstrip("/")
VOICE_SERVICE_URL = os.environ.get("VOICE_SERVICE_URL", "http://127.0.0.1:8003").rstrip("/")
AGENT_SERVICE_URL = os.environ.get("AGENT_SERVICE_URL", "http://127.0.0.1:8004").rstrip("/")
VISION_SERVICE_URL = os.environ.get("VISION_SERVICE_URL", "http://127.0.0.1:8005").rstrip("/")
