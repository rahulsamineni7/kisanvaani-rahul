"""FastAPI microservice for Sarvam multilingual STT and TTS."""

import base64
from typing import Any, Dict, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from services.voice_service.sarvam_voice import SarvamVoiceClient

app = FastAPI(title="KisanVaani Voice Service", version="1.0.0")
voice_client = SarvamVoiceClient()


class TTSRequest(BaseModel):
    text: str
    language: str = "hi"
    speaker: Optional[str] = None
    sample_rate: int = 16000


class STTB64Request(BaseModel):
    audio_base64: str
    filename: str = "audio.wav"
    content_type: str = "audio/wav"
    language_code: str = "unknown"


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "service": "voice-service", "stt_model": "saaras:v4", "tts_model": "bulbul:v4-flash"}


@app.post("/stt")
async def stt_upload(
    file: UploadFile = File(...),
    language_code: str = Form(default="unknown"),
) -> Dict[str, Any]:
    raw = await file.read()
    res = await voice_client.transcribe(
        audio_bytes=raw,
        filename=file.filename or "audio.wav",
        content_type=file.content_type or "audio/wav",
        language_code=language_code,
    )
    if res.get("error") and not res.get("transcript"):
        raise HTTPException(status_code=502, detail=res["error"])
    return res


@app.post("/stt/base64")
async def stt_base64(req: STTB64Request) -> Dict[str, Any]:
    raw = base64.b64decode(req.audio_base64)
    res = await voice_client.transcribe(
        audio_bytes=raw,
        filename=req.filename,
        content_type=req.content_type,
        language_code=req.language_code,
    )
    if res.get("error") and not res.get("transcript"):
        raise HTTPException(status_code=502, detail=res["error"])
    return res


@app.post("/tts")
async def tts(req: TTSRequest) -> Dict[str, Any]:
    res = await voice_client.synthesize(
        text=req.text,
        language=req.language,
        speaker=req.speaker,
        sample_rate=req.sample_rate,
    )
    if res.get("error") and not res.get("audio_base64"):
        raise HTTPException(status_code=502, detail=res["error"])
    return res
