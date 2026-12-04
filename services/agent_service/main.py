"""FastAPI microservice for the Multi-Agent Orchestrator & Safety Guardrails."""

import base64
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from shared.auth import UserIdentity, verify_token
from services.agent_service.orchestrator import KisanVaaniOrchestrator

app = FastAPI(title="KisanVaani Agent Service", version="1.0.0")
orchestrator = KisanVaaniOrchestrator()


def require_actor(authorization: Optional[str] = Header(default=None)) -> UserIdentity:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    identity = verify_token(authorization.split(" ", 1)[1].strip())
    if not identity:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return identity


class QueryRequest(BaseModel):
    question: str
    language: Optional[str] = None
    image_base64: Optional[str] = None
    used_stt: bool = False
    want_tts: bool = False


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "service": "agent-service", "llm_model": "sarvam-105b-conversations"}


@app.post("/query")
async def query(req: QueryRequest, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    img_bytes = base64.b64decode(req.image_base64) if req.image_base64 else None
    return await orchestrator.handle_query(
        question=req.question,
        actor=actor,
        language=req.language,
        image_bytes=img_bytes,
        used_stt=req.used_stt,
        want_tts=req.want_tts,
    )
