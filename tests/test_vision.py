"""Tests for Vision Service photo quality gating and rust detection."""

from pathlib import Path
from services.vision_service.analyzer import analyze_leaf_image
from shared.config import get_data_pack_dir


def test_quality_gate_images():
    img_dir = get_data_pack_dir() / "images" / "quality_tests"

    dark = analyze_leaf_image((img_dir / "leaf_too_dark.jpg").read_bytes())
    assert dark["quality_ok"] is False
    assert dark["quality_issue"] == "too_dark"
    assert dark["ask_retake"] is True

    blurry = analyze_leaf_image((img_dir / "leaf_blurry.jpg").read_bytes())
    assert blurry["quality_ok"] is False
    assert blurry["quality_issue"] == "blurry"
    assert blurry["ask_retake"] is True

    clear = analyze_leaf_image((img_dir / "leaf_clear_synthetic.jpg").read_bytes())
    assert clear["quality_ok"] is True
    assert clear["ask_retake"] is False
    assert clear["predicted_symptom"] == "rust"
