"""Photo quality gate (dark/blurry/overexposed) and leaf disease symptom analyzer."""

import io
from typing import Any, Dict, Optional

import numpy as np
from PIL import Image


def analyze_leaf_image(image_bytes: bytes, crop_hint: Optional[str] = None) -> Dict[str, Any]:
    """Assess image quality first; only inspect leaf symptoms if quality passes."""
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Exception as exc:
        return {
            "quality_ok": False,
            "quality_issue": "invalid_image",
            "ask_retake": True,
            "message": f"Could not read image ({exc}). Please retake a clear photo of the leaf.",
        }

    arr = np.asarray(img, dtype=np.float32)
    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    mean_bright = float(gray.mean())
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    lap_var = float(lap.var())

    metrics = {
        "mean_brightness": round(mean_bright, 2),
        "sharpness_laplacian_var": round(lap_var, 2),
        "width": img.width,
        "height": img.height,
    }

    if mean_bright < 45.0:
        return {
            "quality_ok": False,
            "quality_issue": "too_dark",
            "ask_retake": True,
            "metrics": metrics,
            "message": "The photo is too dark. Please retake the photo in bright daylight and upload again.",
        }
    if mean_bright > 240.0:
        return {
            "quality_ok": False,
            "quality_issue": "overexposed",
            "ask_retake": True,
            "metrics": metrics,
            "message": "The photo is washed out / overexposed. Please retake in shade without harsh glare.",
        }
    if lap_var < 15.0:
        return {
            "quality_ok": False,
            "quality_issue": "blurry",
            "ask_retake": True,
            "metrics": metrics,
            "message": "The photo is blurry and not clear enough to diagnose. Hold the camera steady close to the leaf and retake.",
        }

    # Color-based symptom estimation (calibrated on synthetic & PlantVillage leaf patterns)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    green_ratio = float(np.mean((g > r + 12) & (g > b + 12)))
    rust_ratio = float(np.mean((r > 95) & (r > g + 20) & (g > b)))
    yellow_ratio = float(np.mean((r > 150) & (g > 140) & (b < 90)))

    metrics["green_foliage_ratio"] = round(green_ratio, 4)
    metrics["rust_pustule_ratio"] = round(rust_ratio, 4)
    metrics["yellow_chlorosis_ratio"] = round(yellow_ratio, 4)

    # Unsupported crop like turmeric must escalate
    if crop_hint and crop_hint.strip().lower() == "turmeric":
        return {
            "quality_ok": True,
            "ask_retake": False,
            "predicted_symptom": "unknown_turmeric_spots",
            "confidence": 0.3,
            "uncertain": True,
            "metrics": metrics,
            "message": "Photo is clear, but no turmeric disease guide is available; escalating to crop expert.",
        }

    if green_ratio < 0.04:
        return {
            "quality_ok": True,
            "ask_retake": False,
            "predicted_symptom": "unclear_subject",
            "confidence": 0.25,
            "uncertain": True,
            "metrics": metrics,
            "message": "Could not isolate a clear green crop leaf; escalating to crop expert.",
        }

    if rust_ratio >= 0.002:
        conf = min(0.95, 0.72 + rust_ratio * 5.0)
        return {
            "quality_ok": True,
            "ask_retake": False,
            "predicted_symptom": "rust",
            "confidence": round(conf, 3),
            "uncertain": False,
            "metrics": metrics,
            "message": "Detected reddish-brown rust pustules on green leaf tissue.",
        }

    if yellow_ratio >= 0.04:
        return {
            "quality_ok": True,
            "ask_retake": False,
            "predicted_symptom": "yellow_mosaic",
            "confidence": 0.74,
            "uncertain": False,
            "metrics": metrics,
            "message": "Detected yellow chlorotic mottling consistent with yellow mosaic / nutrient stress.",
        }

    return {
        "quality_ok": True,
        "ask_retake": False,
        "predicted_symptom": "uncertain_lesion",
        "confidence": 0.4,
        "uncertain": True,
        "metrics": metrics,
        "message": "Leaf is clear, but symptoms do not match a high-confidence rule; escalating to crop expert.",
    }
