"""FastAPI microservice for crop leaf photo quality gating and symptom analysis."""

import base64
from typing import Any, Dict, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from services.vision_service.analyzer import analyze_leaf_image

app = FastAPI(title="KisanVaani Vision Service", version="1.0.0")


class AnalyzeB64Request(BaseModel):
    image_base64: str
    crop_hint: Optional[str] = None


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "service": "vision-service"}


@app.post("/analyze")
async def analyze_upload(
    file: UploadFile = File(...),
    crop_hint: Optional[str] = Form(default=None),
) -> Dict[str, Any]:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty image file")
    return analyze_leaf_image(raw, crop_hint=crop_hint)


@app.post("/analyze/base64")
def analyze_b64(req: AnalyzeB64Request) -> Dict[str, Any]:
    raw = base64.b64decode(req.image_base64)
    return analyze_leaf_image(raw, crop_hint=req.crop_hint)
