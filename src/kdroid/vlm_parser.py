from __future__ import annotations

import json


def parse_vlm_response(raw_text: str) -> dict:
    try:
        start, end = raw_text.index("{"), raw_text.rindex("}") + 1
        parsed = json.loads(raw_text[start:end])
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, json.JSONDecodeError, TypeError):
        pass
    return {
        "is_target_crop": False,
        "status": "unknown",
        "disease_guess": None,
        "ripeness": "not_applicable",
        "confidence": "low",
        "notes": f"Could not parse model response: {str(raw_text)[:200]}",
    }


def is_crop_detected(parsed: dict) -> bool:
    if parsed.get("is_target_crop") is not None:
        return bool(parsed["is_target_crop"])
    return str(parsed.get("status", "")).strip().lower() in ("healthy", "diseased", "caution")


def map_status_for_dashboard(status: str | None, is_target_crop: bool | None = None) -> str:
    if is_target_crop is False:
        return "not_target"
    norm = str(status or "").strip().lower()
    if norm in ("healthy", "diseased", "caution", "not_target"):
        return norm
    if norm in ("not_applicable", "non_target", "none", "no_crop"):
        return "not_target"
    return "caution"
