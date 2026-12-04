"""KisanVaani API Gateway: Auth, Voice/Photo/Text Orchestration Proxy, and Responsive Web UI."""

import base64
import os
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from shared.auth import verify_token
from shared.config import (
    AGENT_SERVICE_URL,
    DATA_SERVICE_URL,
    KNOWLEDGE_SERVICE_URL,
    VOICE_SERVICE_URL,
)

app = FastAPI(title="KisanVaani Gateway", version="1.0.0")
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

IN_PROCESS = os.environ.get("IN_PROCESS_SERVICES", "0") == "1"

# Lazy local adapters when running in single-process local mode (without Docker)
_local_repo = None
_local_orch = None
_local_voice = None
_local_kb = None


def _ensure_local():
    global _local_repo, _local_orch, _local_voice, _local_kb
    if _local_repo is None:
        from services.agent_service.clients import ServiceClients
        from services.agent_service.orchestrator import KisanVaaniOrchestrator
        from services.voice_service.sarvam_voice import SarvamVoiceClient

        clients = ServiceClients(in_process=True)
        clients._ensure_local()
        _local_repo = clients._data_repo
        _local_kb = clients._retriever
        _local_orch = KisanVaaniOrchestrator(clients=clients)
        _local_voice = SarvamVoiceClient()


def _get_actor(authorization: Optional[str]):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    actor = verify_token(authorization.split(" ", 1)[1].strip())
    if not actor:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return actor


class LoginReq(BaseModel):
    user_id: str


class AskTextReq(BaseModel):
    question: str
    language: Optional[str] = None
    want_tts: bool = True
    image_base64: Optional[str] = None


@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
async def health() -> Dict[str, Any]:
    if IN_PROCESS:
        _ensure_local()
        return {"status": "ok", "mode": "in-process", "chunks": len(_local_kb.chunks)}
    return {"status": "ok", "mode": "microservices"}


@app.get("/api/auth/demo-users")
async def demo_users() -> Dict[str, Any]:
    if IN_PROCESS:
        _ensure_local()
        return _local_repo.list_demo_users()
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"{DATA_SERVICE_URL}/auth/demo-users")
        r.raise_for_status()
        return r.json()


@app.post("/api/auth/login")
async def login(req: LoginReq) -> Dict[str, Any]:
    if IN_PROCESS:
        _ensure_local()
        from shared.auth import issue_token
        identity = _local_repo.get_user_identity(req.user_id)
        if not identity:
            raise HTTPException(status_code=404, detail=f"Unknown user_id: {req.user_id}")
        return {
            "access_token": issue_token(identity),
            "token_type": "bearer",
            "user": {
                "user_id": identity.user_id,
                "role": identity.role,
                "name": identity.name,
                "district": identity.district,
                "state": identity.state,
                "preferred_language": identity.preferred_language,
                "domains": identity.domains,
            },
        }
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.post(f"{DATA_SERVICE_URL}/auth/login", json=req.model_dump())
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Unknown user_id")
        r.raise_for_status()
        return r.json()


@app.post("/api/ask")
async def ask_text(req: AskTextReq, authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    actor = _get_actor(authorization)
    if IN_PROCESS:
        _ensure_local()
        img_bytes = base64.b64decode(req.image_base64) if req.image_base64 else None
        res = await _local_orch.handle_query(
            question=req.question,
            actor=actor,
            language=req.language,
            image_bytes=img_bytes,
            used_stt=False,
            want_tts=req.want_tts,
        )
        if req.want_tts:
            tts = await _local_voice.synthesize(res["answer"], language=res["language"])
            res["audio_base64"] = tts.get("audio_base64", "")
            res["tts_speaker"] = tts.get("speaker", "")
        return res

    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"{AGENT_SERVICE_URL}/query",
            headers={"Authorization": authorization},
            json=req.model_dump(),
        )
        r.raise_for_status()
        res = r.json()
        if req.want_tts:
            tts_r = await client.post(
                f"{VOICE_SERVICE_URL}/tts",
                json={"text": res["answer"], "language": res["language"]},
            )
            if tts_r.status_code == 200:
                tts_data = tts_r.json()
                res["audio_base64"] = tts_data.get("audio_base64", "")
                res["tts_speaker"] = tts_data.get("speaker", "")
        return res


@app.post("/api/ask/multimodal")
async def ask_multimodal(
    question: str = Form(default=""),
    language: Optional[str] = Form(default=None),
    want_tts: bool = Form(default=True),
    audio: Optional[UploadFile] = File(default=None),
    image: Optional[UploadFile] = File(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    actor = _get_actor(authorization)
    used_stt = False
    transcript_info: Dict[str, Any] = {}
    q_text = question.strip()

    audio_bytes = await audio.read() if audio else b""
    image_bytes = await image.read() if image else b""

    if audio_bytes:
        used_stt = True
        if IN_PROCESS:
            _ensure_local()
            stt = await _local_voice.transcribe(
                audio_bytes=audio_bytes,
                filename=audio.filename or "voice.webm",
                content_type=audio.content_type or "audio/webm",
                language_code=language or "unknown",
            )
        else:
            async with httpx.AsyncClient(timeout=25.0) as client:
                sr = await client.post(
                    f"{VOICE_SERVICE_URL}/stt",
                    data={"language_code": language or "unknown"},
                    files={"file": (audio.filename or "voice.webm", audio_bytes, audio.content_type or "audio/webm")},
                )
                sr.raise_for_status()
                stt = sr.json()
        transcript_info = stt
        if stt.get("transcript"):
            q_text = stt["transcript"]
            if not language and stt.get("language_code"):
                language = stt["language_code"].split("-")[0]

    if not q_text and not image_bytes:
        raise HTTPException(status_code=400, detail="Provide a text question, voice audio, or crop photo.")
    if not q_text and image_bytes:
        q_text = "What is wrong with my crop?"

    if IN_PROCESS:
        _ensure_local()
        res = await _local_orch.handle_query(
            question=q_text,
            actor=actor,
            language=language,
            image_bytes=image_bytes or None,
            used_stt=used_stt,
            want_tts=want_tts,
        )
        if want_tts:
            tts = await _local_voice.synthesize(res["answer"], language=res["language"])
            res["audio_base64"] = tts.get("audio_base64", "")
            res["tts_speaker"] = tts.get("speaker", "")
    else:
        img_b64 = base64.b64encode(image_bytes).decode("ascii") if image_bytes else None
        async with httpx.AsyncClient(timeout=30.0) as client:
            ar = await client.post(
                f"{AGENT_SERVICE_URL}/query",
                headers={"Authorization": authorization},
                json={
                    "question": q_text,
                    "language": language,
                    "image_base64": img_b64,
                    "used_stt": used_stt,
                    "want_tts": want_tts,
                },
            )
            ar.raise_for_status()
            res = ar.json()
            if want_tts:
                tr = await client.post(
                    f"{VOICE_SERVICE_URL}/tts",
                    json={"text": res["answer"], "language": res["language"]},
                )
                if tr.status_code == 200:
                    td = tr.json()
                    res["audio_base64"] = td.get("audio_base64", "")
                    res["tts_speaker"] = td.get("speaker", "")

    res["transcript"] = q_text
    if transcript_info:
        res["stt_meta"] = transcript_info
    return res


@app.get("/api/escalations")
async def escalations(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    actor = _get_actor(authorization)
    if IN_PROCESS:
        _ensure_local()
        return {"tickets": _local_repo.list_escalations(actor)}
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"{DATA_SERVICE_URL}/escalations", headers={"Authorization": authorization})
        r.raise_for_status()
        return r.json()


@app.get("/api/farmers")
async def scoped_farmers(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    actor = _get_actor(authorization)
    if IN_PROCESS:
        _ensure_local()
        from services.data_service.db import AccessDeniedError
        try:
            return {"farmers": _local_repo.list_district_farmers(actor)}
        except AccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"{DATA_SERVICE_URL}/farmers", headers={"Authorization": authorization})
        if r.status_code == 403:
            raise HTTPException(status_code=403, detail=r.json().get("detail", "Forbidden"))
        r.raise_for_status()
        return r.json()


@app.get("/api/knowledge/documents")
async def kb_documents() -> Dict[str, Any]:
    if IN_PROCESS:
        _ensure_local()
        seen = {}
        for c in _local_kb.chunks:
            if c.doc_id not in seen:
                seen[c.doc_id] = {
                    "doc_id": c.doc_id,
                    "filename": c.filename,
                    "title": c.title,
                    "language": c.language,
                    "domain": c.domain,
                    "version": c.version,
                    "is_current": c.is_current,
                    "ocr_used": c.ocr_used,
                }
        return {"documents": list(seen.values())}
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"{KNOWLEDGE_SERVICE_URL}/documents")
        r.raise_for_status()
        return r.json()


@app.get("/api/data/quality-report")
async def quality_report() -> Dict[str, Any]:
    if IN_PROCESS:
        _ensure_local()
        from services.data_service.audit import run_data_quality_audit
        return run_data_quality_audit(_local_repo.data_pack_dir)
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"{DATA_SERVICE_URL}/data/quality-report")
        r.raise_for_status()
        return r.json()
