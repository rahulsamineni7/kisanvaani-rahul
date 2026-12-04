"""Sarvam AI STT (saaras:v4) and TTS (bulbul:v4-flash) client inherited from ccallnew."""

import base64
import csv
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from shared.config import (
    SARVAM_API_KEY,
    SARVAM_BASE_URL,
    SARVAM_STT_MODEL,
    SARVAM_TTS_MODEL,
    get_data_pack_dir,
)
from services.voice_service.tts_normalizer import normalize_for_tts

LANG_TO_BCP47 = {
    "en": "en-IN",
    "hi": "hi-IN",
    "hi-en": "hi-IN",
    "mr": "mr-IN",
    "te": "te-IN",
    "ta": "ta-IN",
}

DEFAULT_SPEAKER_BY_LANG = {
    "en-IN": "roopa_en_conversational",
    "hi-IN": "shreya_hi_conversational",
    "mr-IN": "ishita_mr_conversational",
    "te-IN": "kavitha_te_conversation",
    "ta-IN": "gokul_ta_narration",
}


def normalize_lang(lang: Optional[str]) -> str:
    if not lang:
        return "hi-IN"
    clean = lang.strip().lower()
    if clean in LANG_TO_BCP47:
        return LANG_TO_BCP47[clean]
    if "-" in clean:
        prefix = clean.split("-")[0]
        return LANG_TO_BCP47.get(prefix, "en-IN")
    return "en-IN"


def detect_script_lang(text: str, fallback: str = "en-IN") -> str:
    if not text:
        return normalize_lang(fallback)
    if any("\u0C00" <= c <= "\u0C7F" for c in text):
        return "te-IN"
    if any("\u0B80" <= c <= "\u0BFF" for c in text):
        return "ta-IN"
    if any("\u0900" <= c <= "\u097F" for c in text):
        # Preserve Marathi if caller asked in Marathi, else Hindi
        return "mr-IN" if "mr" in (fallback or "").lower() else "hi-IN"
    return normalize_lang(fallback)


def _load_domain_keyterms(data_pack_dir: Optional[Path] = None) -> List[str]:
    terms = [
        "KisanVaani", "KrishiSathi", "soybean", "onion", "cotton", "paddy", "chilli",
        "turmeric", "groundnut", "wheat", "gram", "Indore", "Ujjain", "Lasalgaon",
        "Nashik", "Niphad", "Jalgaon", "Warangal", "Nalgonda", "Thanjavur", "Erode",
        "DAP", "Urea", "KCC", "Tebucarb", "Florimectin", "Quinathrin", "Imidrin",
        "Hexaprozole", "Endovane", "Carbosulfex", "Paracloride", "lal dawa",
    ]
    try:
        gpath = (data_pack_dir or get_data_pack_dir()) / "structured" / "glossary.csv"
        with gpath.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                for col in ("term", "romanised"):
                    val = (row.get(col) or "").strip()
                    if val and val not in terms:
                        terms.append(val)
    except Exception:
        pass
    return terms[:45]


class SarvamVoiceClient:
    """Async Sarvam AI client for multilingual Indic STT and TTS."""

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = (api_key or os.environ.get("SARVAM_API_KEY") or SARVAM_API_KEY).strip()
        self.keyterms = _load_domain_keyterms()

    async def transcribe(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        content_type: str = "audio/wav",
        language_code: str = "unknown",
    ) -> Dict[str, Any]:
        if not audio_bytes or len(audio_bytes) < 200:
            return {"transcript": "", "language_code": language_code, "provider": "none", "error": "empty audio"}
        if not self.api_key:
            return {"transcript": "", "language_code": language_code, "provider": "none", "error": "missing SARVAM_API_KEY"}

        bcp_lang = "unknown" if language_code in ("auto", "unknown", "") else normalize_lang(language_code)
        headers = {"api-subscription-key": self.api_key}
        files = {"file": (filename, audio_bytes, content_type)}
        data: Dict[str, Any] = {
            "model": SARVAM_STT_MODEL,
            "language_code": bcp_lang,
        }
        if "saaras:v4" in SARVAM_STT_MODEL:
            data["mode"] = "transcribe"
            data["keyterms"] = json.dumps(self.keyterms, ensure_ascii=False)

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{SARVAM_BASE_URL}/speech-to-text",
                headers=headers,
                data=data,
                files=files,
            )
            if resp.status_code != 200:
                return {
                    "transcript": "",
                    "language_code": bcp_lang,
                    "provider": SARVAM_STT_MODEL,
                    "error": f"HTTP {resp.status_code}: {resp.text[:200]}",
                }
            payload = resp.json()
            return {
                "transcript": (payload.get("transcript") or "").strip(),
                "language_code": payload.get("language_code") or bcp_lang,
                "provider": SARVAM_STT_MODEL,
            }

    async def synthesize(
        self,
        text: str,
        language: str = "hi",
        speaker: Optional[str] = None,
        sample_rate: int = 16000,
    ) -> Dict[str, Any]:
        clean = normalize_for_tts(text, lang_code=normalize_lang(language))
        if not clean:
            return {"audio_base64": "", "format": "wav", "error": "empty text"}
        if not self.api_key:
            return {"audio_base64": "", "format": "wav", "error": "missing SARVAM_API_KEY"}

        lang_bcp = detect_script_lang(clean, fallback=language)
        chosen_speaker = speaker or DEFAULT_SPEAKER_BY_LANG.get(lang_bcp, "shreya_hi_conversational")

        # Keep within Sarvam single-request character limit (~480 chars)
        clipped = clean[:480]
        headers = {
            "api-subscription-key": self.api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "inputs": [clipped],
            "target_language_code": lang_bcp,
            "speaker": chosen_speaker,
            "pace": float(os.environ.get("SARVAM_PACE", "1.02")),
            "speech_sample_rate": sample_rate,
            "enable_preprocessing": True,
            "model": SARVAM_TTS_MODEL,
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(f"{SARVAM_BASE_URL}/text-to-speech", headers=headers, json=payload)
            if resp.status_code != 200:
                return {
                    "audio_base64": "",
                    "format": "wav",
                    "language_code": lang_bcp,
                    "speaker": chosen_speaker,
                    "error": f"HTTP {resp.status_code}: {resp.text[:200]}",
                }
            data = resp.json()
            audios = data.get("audios") or []
            if not audios:
                return {"audio_base64": "", "format": "wav", "error": "no audio returned"}
            return {
                "audio_base64": audios[0],
                "format": "wav",
                "sample_rate": sample_rate,
                "language_code": lang_bcp,
                "speaker": chosen_speaker,
                "model": SARVAM_TTS_MODEL,
                "normalized_text": clipped,
            }
