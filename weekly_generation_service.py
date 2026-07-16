"""
Weekly triathlon training plan automation engine with persistent athlete memory.

This service remains separate from API endpoints.
It loads user memory from Firestore, builds Gemini context,
validates the generated plan, and saves both plan + generation metadata.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Tuple

from firebase_admin import firestore as admin_firestore
from google.cloud.exceptions import GoogleCloudError
from google.genai import types

from gemini import GEMINI_MODEL, _initialize_client
from firestore import DEFAULT_USER_ID, USERS_COLLECTION, init_firestore
from firestore_serializer import serialize_firestore_response


logger = logging.getLogger(__name__)

PROMPT_VERSION = "puff-coach-v2"
DAY_REQUIRED_FIELDS = [
    "date",
    "morning_session",
    "afternoon_session",
]

SESSION_REQUIRED_FIELDS = [
    "training_type",
    "session_name",
    "purpose",
    "technique_focus",
    "warmup",
    "main_session",
    "cooldown",
    "duration_minutes",
    "intensity",
    "notes",
]


LEGACY_SESSION_FIELDS = [
    "training_type",
    "session_name",
    "purpose",
    "warmup",
    "main_session",
    "cooldown",
    "duration_minutes",
    "intensity",
    "notes",
]


class WeeklyGenerationValidationError(ValueError):
    """Raised when the generated weekly plan fails structural/macro validation."""


def _load_puff_system_prompt() -> str:
    prompt_path = Path(__file__).parent / "prompts" / "puff_coach.txt"
    if not prompt_path.exists():
        raise FileNotFoundError(
            f"System prompt file not found at {prompt_path}. "
            "Please create prompts/puff_coach.txt."
        )

    prompt_content = prompt_path.read_text().strip()
    if not prompt_content:
        raise ValueError(f"System prompt file at {prompt_path} is empty")
    return prompt_content


def _default_puff_profile() -> Dict[str, Any]:
    return {
        "name": "Puff",
        "sport": "triathlon",
        "race_name": "Noosa Triathlon",
        "race_date": "2026-10-28",
        "race_distance": "olympic",
        "current_level": "beginner",
        "goals": ["finish"],
        "weekly_training_days": 6,
        "available_training_time": "before or after work",
        "swim_background": "beginner",
        "bike_background": "novice",
        "run_background": "strongest discipline",
        "injuries": "",
        "strength_training": True,
    }


def _coerce_number(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)

    if value is None:
        return None

    text = str(value).strip()
    if not text:
        return None

    number_chars = ""
    for ch in text:
        if ch.isdigit() or ch in {".", "-"}:
            number_chars += ch
        elif number_chars:
            break

    try:
        return float(number_chars) if number_chars else None
    except ValueError:
        return None


def _safe_doc_data(doc: Any) -> Dict[str, Any]:
    if not doc or not getattr(doc, "exists", False):
        return {}
    data = doc.to_dict()
    return data if isinstance(data, dict) else {}


def _parse_race_date(profile: Dict[str, Any]) -> date | None:
    athlete = profile.get("athlete", {}) if isinstance(profile, dict) else {}
    race_date_str = ""
    if isinstance(athlete, dict):
        race_date_str = str(athlete.get("race_date") or "").strip()
    if not race_date_str:
        race_date_str = str(profile.get("race_date") or "").strip() if isinstance(profile, dict) else ""

    if not race_date_str:
        return None

    try:
        return datetime.strptime(race_date_str, "%Y-%m-%d").date()
    except ValueError:
        return None


def _compute_weeks_until_race(profile: Dict[str, Any], current_date: date) -> int:
    race_date = _parse_race_date(profile)
    if not race_date:
        return 0
    delta_days = (race_date - current_date).days
    if delta_days <= 0:
        return 0
    return (delta_days + 6) // 7


def _phase_from_weeks(weeks_until_race: int) -> str:
    if weeks_until_race == 0:
        return "RACE WEEK"
    if weeks_until_race <= 2:
        return "TAPER"
    if weeks_until_race <= 6:
        return "PEAK"
    if weeks_until_race <= 12:
        return "BUILD"
    if weeks_until_race <= 20:
        return "BASE / DEVELOPMENT"
    return "BASE BUILD"


def _load_user_documents(db: admin_firestore.Client, user_id: str) -> Dict[str, Any]:
    user_ref = db.collection(USERS_COLLECTION).document(user_id)
    user_doc = user_ref.get()

    root_data = user_doc.to_dict() if user_doc.exists else {}
    if not isinstance(root_data, dict):
        root_data = {}

    profile_from_root = root_data.get("profile", {})
    if not isinstance(profile_from_root, dict):
        profile_from_root = {}

    feedback_history: List[Dict[str, Any]] = []
    feedback_query = (
        user_ref.collection("feedbackHistory")
        .order_by("created_at", direction=admin_firestore.Query.DESCENDING)
        .limit(60)
    )
    for doc in feedback_query.stream():
        row = doc.to_dict() or {}
        if isinstance(row, dict):
            feedback_history.append(row)

    legacy_profile = _safe_doc_data(user_ref.collection("profile").document("current").get())
    profile = profile_from_root or legacy_profile
    if not isinstance(profile, dict) or not profile:
        profile = {"athlete": _default_puff_profile(), "timezone": "Australia/Brisbane"}

    return {
        "profile": profile,
        "feedback_history": feedback_history,
    }


def _extract_history_signals(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    previous_sessions: List[str] = []
    recently_used_workouts: List[str] = []

    for entry in history:
        if not isinstance(entry, dict):
            continue

        session_name = entry.get("session_name") or entry.get("training_type")
        if isinstance(session_name, str) and session_name.strip():
            previous_sessions.append(session_name.strip())

        workout_marker = entry.get("main_session")
        if isinstance(workout_marker, str) and workout_marker.strip():
            recently_used_workouts.append(workout_marker.strip())

    return {
        "previous_sessions": previous_sessions,
        "recently_used_workouts": recently_used_workouts,
    }


def _build_generation_context(
    user_id: str,
    user_docs: Dict[str, Any],
    history: List[Dict[str, Any]],
) -> Dict[str, Any]:
    profile = user_docs.get("profile", {})
    athlete_profile = profile.get("athlete", profile)
    if not isinstance(athlete_profile, dict):
        athlete_profile = _default_puff_profile()

    if not athlete_profile.get("race_name"):
        athlete_profile["race_name"] = "Noosa Triathlon"
    if not athlete_profile.get("race_date"):
        athlete_profile["race_date"] = "2026-10-28"

    feedback_history = user_docs.get("feedback_history", [])

    history_signals = _extract_history_signals(history)

    weeks_until_race = _compute_weeks_until_race(profile, date.today())
    phase = _phase_from_weeks(weeks_until_race)

    return {
        "user_id": user_id,
        "athlete_profile": athlete_profile,
        "timezone": profile.get("timezone", "Australia/Brisbane"),
        "weeks_until_race": weeks_until_race,
        "phase": phase,
        "previous_sessions": history_signals["previous_sessions"],
        "feedback_history": feedback_history,
        "recently_used_workouts": history_signals["recently_used_workouts"],
    }


def _build_user_prompt(context: Dict[str, Any]) -> str:
    context_json = json.dumps(serialize_firestore_response(context), ensure_ascii=False, indent=2)

    return (
        "Generate a 7-day triathlon training plan using the athlete context below.\n\n"
        "ATHLETE MEMORY CONTEXT (JSON):\n"
        f"{context_json}\n\n"
        "PERIODISATION RULES (strict):\n"
        "- 20+ weeks: BASE BUILD\n"
        "- 12-20 weeks: BASE / DEVELOPMENT\n"
        "- 6-12 weeks: BUILD\n"
        "- 3-6 weeks: PEAK\n"
        "- 1-2 weeks: TAPER\n"
        "- Race week: RACE WEEK\n"
        "Use phase-appropriate volume and intensity for the athlete level and race distance.\n\n"
        "SESSION RULES:\n"
        "- Include swim, bike, run, and recovery across the week.\n"
        "- Include strength sessions when athlete_profile.strength_training is true.\n"
        "- Keep progression safe and practical.\n"
        "- Respect injuries and available training time.\n"
        "- Use specific workout details in main_session.\n\n"
        "OUTPUT RULES:\n"
        "- Return ONLY valid JSON with no markdown, no prose, no code fences.\n"
        "- Return exactly 7 day entries in days.\n"
        "- duration_minutes should be numeric when possible.\n\n"
        "REQUIRED JSON SHAPE:\n"
        "{\n"
        "  \"week_overview\": \"...\",\n"
        "  \"phase\": \"BASE BUILD | BASE / DEVELOPMENT | BUILD | PEAK | TAPER | RACE WEEK\",\n"
        "  \"weeks_until_race\": number,\n"
        "  \"days\": [\n"
        "    {\n"
        "      \"date\": \"YYYY-MM-DD\",\n"
        "      \"training_type\": \"Swim | Bike | Run | Brick | Strength | Recovery | Rest\",\n"
        "      \"session_name\": \"...\",\n"
        "      \"purpose\": \"...\",\n"
        "      \"warmup\": \"...\",\n"
        "      \"main_session\": \"...\",\n"
        "      \"cooldown\": \"...\",\n"
        "      \"duration_minutes\": number,\n"
        "      \"intensity\": \"Easy | Moderate | Tempo | Threshold | VO2 | Race Pace\",\n"
        "      \"notes\": \"...\"\n"
        "    }\n"
        "  ]\n"
        "}\n"
    )


def _extract_token_usage(response: Any) -> Dict[str, Any]:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return {}

    return {
        "prompt_tokens": getattr(usage, "prompt_token_count", None),
        "candidates_tokens": getattr(usage, "candidates_token_count", None),
        "total_tokens": getattr(usage, "total_token_count", None),
    }


def _extract_json_object_from_response(response_text: str) -> Dict[str, Any]:
    """Extract and parse exactly one JSON object from a Gemini text response."""
    text = str(response_text or "").strip()
    if not text:
        raise ValueError("Gemini returned an empty response")

    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace == -1 or last_brace == -1 or last_brace < first_brace:
        raise ValueError("Gemini response does not contain a valid JSON object boundary")

    cleaned = text[first_brace:last_brace + 1]

    try:
        parsed, parsed_end = json.JSONDecoder().raw_decode(cleaned)
    except json.JSONDecodeError as exc:
        logger.error(
            "Failed to parse Gemini JSON. Error: %s\n"
            "--- FIRST 500 chars ---\n%s\n"
            "--- LAST 500 chars ---\n%s",
            exc,
            cleaned[:500],
            cleaned[-500:],
        )
        raise ValueError(f"Gemini returned invalid JSON after cleanup: {exc}") from exc

    trailing = cleaned[parsed_end:].strip()
    if trailing:
        logger.warning("Gemini response contained trailing data after first JSON object; ignoring trailing content.")

    if not isinstance(parsed, dict):
        raise ValueError("Gemini response JSON is not an object")

    return parsed


def _call_gemini_with_context(context: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
    system_prompt = _load_puff_system_prompt()
    client = _initialize_client()
    user_prompt = _build_user_prompt(context)
    last_error: ValueError | None = None

    for attempt in range(1, 3):
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[system_prompt, user_prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=1,
                max_output_tokens=8192,
            ),
        )

        if not getattr(response, "text", None):
            raise ValueError("Gemini returned an empty response")

        response_text = str(response.text).strip()
        logger.debug(
            "Gemini raw response (pre-cleanup) --- FIRST 500 ---\n%s",
            response_text[:500],
        )
        logger.debug(
            "Gemini raw response (pre-cleanup) --- LAST 500 ---\n%s",
            response_text[-500:],
        )

        try:
            plan = _extract_json_object_from_response(response_text)
            return plan, _extract_token_usage(response), GEMINI_MODEL
        except ValueError as exc:
            last_error = exc
            logger.warning(
                "Gemini JSON parse failed on attempt %s/2. Last 1000 chars of response:\n%s",
                attempt,
                response_text[-1000:],
            )
            if attempt == 2:
                raise

    raise last_error or ValueError("Gemini JSON generation failed")


def _validate_session_object(
    session_payload: Dict[str, Any],
    session_label: str,
    errors: List[str],
) -> None:
    if not isinstance(session_payload, dict):
        errors.append(f"{session_label} must be an object")
        return

    for field in SESSION_REQUIRED_FIELDS:
        if field not in session_payload:
            errors.append(f"{session_label}.{field} is missing")

    duration_value = session_payload.get("duration_minutes")
    if _coerce_number(duration_value) is None:
        errors.append(f"{session_label}.duration_minutes missing or non-numeric")


def _validate_generated_plan(plan: Dict[str, Any], required_fields: List[str]) -> Dict[str, Any]:
    """Validate weekly triathlon training plan structure."""
    errors: List[str] = []

    if not isinstance(plan.get("week_overview"), (str, dict)):
        errors.append("'week_overview' must be a string or object")

    if not plan.get("phase"):
        errors.append("'phase' is required")

    if plan.get("weeks_until_race") in (None, ""):
        errors.append("'weeks_until_race' is required")

    days = plan.get("days")
    if not isinstance(days, list):
        errors.append("'days' must be a list")
        days = []

    if len(days) != 7:
        errors.append(f"Expected 7 days, found {len(days)}")

    for idx, day in enumerate(days):
        prefix = f"days[{idx}]"
        if not isinstance(day, dict):
            errors.append(f"{prefix} must be an object")
            continue

        for field in required_fields:
            if field not in day:
                errors.append(f"{prefix}.{field} is missing")

        morning_session = day.get("morning_session")
        _validate_session_object(morning_session, f"{prefix}.morning_session", errors)

        afternoon_session = day.get("afternoon_session")
        _validate_session_object(afternoon_session, f"{prefix}.afternoon_session", errors)

        # Explicit legacy guard to avoid accepting single-session day schema.
        for legacy_field in LEGACY_SESSION_FIELDS:
            if legacy_field in day:
                errors.append(
                    f"{prefix}.{legacy_field} should be nested under morning_session/afternoon_session"
                )

    if errors:
        raise WeeklyGenerationValidationError("; ".join(errors))

    return {
        "valid": True,
        "days": len(days),
        "required_fields": required_fields,
    }


def _compute_week_window() -> Tuple[str, str, str]:
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    return (
        week_start.strftime("%Y-%m-%d"),
        week_end.strftime("%Y-%m-%d"),
        week_start.strftime("%Y-%m-%d"),
    )


def generate_weekly_plan_with_memory(user_id: str = DEFAULT_USER_ID) -> Dict[str, Any]:
    """
    Generate and persist a weekly triathlon training plan using athlete memory data.

    Writes:
    - users/{userId}/weeklyPlans/{weekId}
    - users/{userId}/generationHistory/{generationId}

    Returns:
        Dict with generation metadata and storage references.
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id must be a non-empty string")

    user_id = user_id.strip()
    if not user_id:
        raise ValueError("user_id must not be blank")

    db = init_firestore()
    user_ref = db.collection(USERS_COLLECTION).document(user_id)
    generation_id = uuid.uuid4().hex
    week_id, week_end_date, week_start_date = _compute_week_window()

    success = False
    token_usage: Dict[str, Any] = {}
    validation_summary: Dict[str, Any] = {}
    error_message = ""
    plan: Dict[str, Any] = {}

    try:
        user_docs = _load_user_documents(db, user_id)
        history: List[Dict[str, Any]] = []
        context = _build_generation_context(user_id=user_id, user_docs=user_docs, history=history)

        required_fields = list(DAY_REQUIRED_FIELDS)

        plan, token_usage, model_name = _call_gemini_with_context(context)
        validation_summary = _validate_generated_plan(plan, required_fields)

        if "weeks_until_race" not in plan:
            plan["weeks_until_race"] = context.get("weeks_until_race", 0)
        if not plan.get("phase"):
            plan["phase"] = context.get("phase", "RACE WEEK")

        success = True

        weekly_doc = {
            "week_id": week_id,
            "week_start_date": week_start_date,
            "week_end_date": week_end_date,
            "status": "draft",
            "generated_at": admin_firestore.SERVER_TIMESTAMP,
            "updated_at": admin_firestore.SERVER_TIMESTAMP,
            "generation_id": generation_id,
            "model": model_name,
            "prompt_version": PROMPT_VERSION,
            "training_plan": plan,
            "days": plan.get("days", []),
            "week_overview": plan.get("week_overview", ""),
            "phase": plan.get("phase", context.get("phase", "RACE WEEK")),
            "weeks_until_race": plan.get("weeks_until_race", context.get("weeks_until_race", 0)),
            "validation_summary": validation_summary,
            "source": "weekly_generation_service",
        }

        user_ref.collection("weeklyPlans").document(week_id).set(weekly_doc, merge=True)

    except Exception as e:
        error_message = f"{type(e).__name__}: {e}"
        logger.error("Weekly generation failed for user=%s: %s", user_id, error_message)

    finally:
        generation_doc = {
            "generationId": generation_id,
            "generatedAt": admin_firestore.SERVER_TIMESTAMP,
            "model": GEMINI_MODEL,
            "promptVersion": PROMPT_VERSION,
            "success": success,
            "tokenUsage": token_usage,
            "userId": user_id,
            "weekId": week_id,
            "generationType": "weekly_plan",
            "validationSummary": validation_summary,
            "error": error_message or None,
        }

        user_ref.collection("generationHistory").document(generation_id).set(generation_doc, merge=True)

    if not success:
        raise ValueError(error_message or "Weekly plan generation failed")

    return {
        "success": True,
        "user_id": user_id,
        "week_id": week_id,
        "generation_id": generation_id,
        "prompt_version": PROMPT_VERSION,
        "token_usage": token_usage,
        "validation_summary": validation_summary,
    }
