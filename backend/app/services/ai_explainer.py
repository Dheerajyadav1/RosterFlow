import json
import urllib.request
from typing import Any, Dict, List

from app.core.config import get_settings


def explain_conflict_with_fallback(
    conflict: Dict[str, Any],
    candidates: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Generate an operational explanation of a validated conflict and backup options.
    Uses Gemini if GEMINI_API_KEY is configured, and falls back deterministically when no API key exists.
    Never modifies rosters or invents staffing numbers.
    """
    settings = get_settings()

    if settings.GEMINI_API_KEY:
        try:
            prompt = (
                "You are an operations scheduling assistant. Using ONLY the validated JSON below, "
                "write a concise 3-sentence operational brief explaining the root cause, risk, and best backup option.\n"
                f"CONFLICT: {json.dumps(conflict)}\nCANDIDATES: {json.dumps(candidates[:3])}"
            )
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{settings.AI_MODEL_NAME}:generateContent?key={settings.GEMINI_API_KEY}"
            )
            req = urllib.request.Request(
                url,
                data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                text = body["candidates"][0]["content"]["parts"][0]["text"]
                return {"source": "gemini_ai", "summary": text.strip()}
        except Exception:
            pass

    # Deterministic structured fallback (always reliable)
    c_type = conflict.get("conflict_type", "CONFLICT")
    date_str = conflict.get("conflict_date", "")
    explanation = conflict.get("explanation", "")
    if candidates:
        top = candidates[0]
        rec_text = (
            f"Top deterministic match: {top['name']} ({top['pod_name']}, score {top['score']}), "
            f"moving workload from {top['existing_workload_units']} to {top['projected_workload_units']}/"
            f"{top['max_daily_workload_units']} units. Reason: {'; '.join(top['reasons'][:2])}."
        )
    else:
        rec_text = (
            "No eligible backup passed hard shift, capacity, and weekly-off constraints. "
            "Consider partial repair across the pod, temporarily reassigning a cross-trained agent, or approving comp-off shift."
        )

    return {
        "source": "deterministic_engine",
        "summary": f"[{c_type} on {date_str}] {explanation} {rec_text}",
    }
