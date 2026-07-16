"""
Automation business logic for scheduled triathlon coach workflows.

This module is intentionally endpoint-agnostic. FastAPI routes should call these
functions and only handle HTTP request/response concerns.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from firebase_admin import firestore as admin_firestore

from firestore import DEFAULT_USER_ID, USERS_COLLECTION, init_firestore
from telegram_service import send_message
from weekly_generation_service import generate_weekly_plan_with_memory


logger = logging.getLogger(__name__)


def _get_user_ref(user_id: str):
    db = init_firestore()
    return db.collection(USERS_COLLECTION).document(user_id)


def _get_user_timezone(user_id: str) -> ZoneInfo:
    user_ref = _get_user_ref(user_id)

    timezone_name = "Australia/Brisbane"
    user_doc = user_ref.get()
    if user_doc.exists:
        root_data = user_doc.to_dict() or {}
        timezone_name = str(root_data.get("timezone") or "Australia/Brisbane")

        profile_data = root_data.get("profile", {})
        if isinstance(profile_data, dict):
            timezone_name = str(profile_data.get("timezone") or timezone_name)

    # Legacy fallback for older profile/current path
    profile_doc = user_ref.collection("profile").document("current").get()
    if profile_doc.exists:
        profile_data = profile_doc.to_dict() or {}
        timezone_name = str(profile_data.get("timezone") or timezone_name)

    try:
        return ZoneInfo(timezone_name)
    except Exception:
        logger.warning("Invalid timezone '%s' for user=%s. Falling back to UTC.", timezone_name, user_id)
        return ZoneInfo("UTC")


def _compute_week_window_for_now(now_local: datetime) -> Dict[str, str]:
    today = now_local.date()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)

    return {
        "week_id": week_start.strftime("%Y-%m-%d"),
        "today": today.strftime("%Y-%m-%d"),
        "day_name": today.strftime("%A"),
        "week_start": week_start.strftime("%Y-%m-%d"),
        "week_end": week_end.strftime("%Y-%m-%d"),
    }


def _find_today_day_payload(weekly_doc: Dict[str, Any], today_date: str, day_name: str) -> Optional[Dict[str, Any]]:
    if not isinstance(weekly_doc, dict):
        return None

    # Preferred source: training_plan.days[]
    training_plan = weekly_doc.get("training_plan", {})
    legacy_meal_plan = weekly_doc.get("meal_plan", {})
    days = []
    if isinstance(training_plan, dict) and isinstance(training_plan.get("days"), list):
        days = training_plan.get("days", [])
    elif isinstance(legacy_meal_plan, dict) and isinstance(legacy_meal_plan.get("days"), list):
        days = legacy_meal_plan.get("days", [])
    elif isinstance(weekly_doc.get("days"), list):
        days = weekly_doc.get("days", [])

    for day in days:
        if not isinstance(day, dict):
            continue
        entry_date = day.get("date")
        entry_name = day.get("day_name") or day.get("day") or day.get("weekday")
        if entry_date == today_date or entry_name == day_name:
            return day

    return None


def _pick(source: Dict[str, Any], keys: List[str], default: Any = "N/A") -> Any:
    for key in keys:
        value = source.get(key)
        if value is not None and value != "":
            return value
    return default


def _infer_sport(training_type: str, session_name: str) -> str:
    text = f"{training_type} {session_name}".lower()
    if "brick" in text:
        return "Bike + Run (Brick)"
    if "swim" in text:
        return "Swim"
    if "bike" in text or "cycle" in text or "ride" in text:
        return "Bike"
    if "run" in text:
        return "Run"
    if "strength" in text or "gym" in text:
        return "Strength"
    if "rest" in text or "recovery" in text:
        return "Recovery"
    return "Triathlon"


def _session_emoji(training_type: str, session_name: str) -> str:
    text = f"{training_type} {session_name}".lower()
    if "brick" in text:
        return "🔥"
    if "swim" in text:
        return "🏊"
    if "bike" in text or "cycle" in text or "ride" in text:
        return "🚴"
    if "run" in text:
        return "🏃"
    if "strength" in text or "gym" in text:
        return "🏋️"
    if "recovery" in text or "mobility" in text:
        return "🧘"
    if "rest" in text:
        return "😴"
    return "🏃"


def _format_weekly_session_summary(label: str, session_payload: Dict[str, Any]) -> List[str]:
    training_type = str(_pick(session_payload, ["training_type"], "")).strip()
    session_name = str(_pick(session_payload, ["session_name"], "")).strip()
    if not training_type and not session_name:
        return []

    primary_text = training_type or session_name
    detail_text = session_name if session_name and session_name != training_type else ""
    session_text = primary_text if not detail_text else f"{primary_text} — {detail_text}"
    emoji = _session_emoji(training_type, session_name)

    return [
        label,
        f"{emoji} {session_text}",
    ]


def _format_week_beginning(week_start: str) -> str:
    try:
        return datetime.strptime(week_start, "%Y-%m-%d").strftime("%-d %B %Y")
    except ValueError:
        return week_start


def _format_day_heading(day_payload: Dict[str, Any]) -> str:
    date_text = str(day_payload.get("date") or "").strip()
    if date_text:
        try:
            return datetime.strptime(date_text, "%Y-%m-%d").strftime("%A").upper()
        except ValueError:
            pass
    return str(_pick(day_payload, ["day_name", "day", "weekday"], "DAY")).upper()


def _format_session_block(title: str, session_payload: Dict[str, Any]) -> List[str]:
    training_type = str(_pick(session_payload, ["training_type", "sport", "discipline"], "Recovery"))
    session_name = str(_pick(session_payload, ["session_name", "name", "title"], "Recovery Session"))
    duration = _pick(session_payload, ["duration_minutes", "duration"], "N/A")
    intensity = _pick(session_payload, ["intensity"], "N/A")
    purpose = _pick(session_payload, ["purpose", "training_goal"], "N/A")
    technique_focus = _pick(session_payload, ["technique_focus", "focus"], "N/A")
    workout = _pick(session_payload, ["main_session", "workout"], "N/A")
    notes = _pick(session_payload, ["notes", "coach_notes"], "N/A")

    return [
        title,
        "",
        f"<b>Sport:</b> {_infer_sport(training_type, session_name)}",
        f"<b>Session:</b> {session_name}",
        f"<b>Duration:</b> {duration}",
        f"<b>Intensity:</b> {intensity}",
        "",
        f"<b>Purpose:</b> {purpose}",
        "",
        f"<b>Technique Focus:</b> {technique_focus}",
        "",
        f"<b>Workout:</b> {workout}",
        "",
        f"<b>Coach Notes:</b> {notes}",
    ]


def _format_today_message(day_payload: Dict[str, Any], weekly_doc: Dict[str, Any], date_text: str) -> str:
    morning_session = day_payload.get("morning_session")
    if not isinstance(morning_session, dict):
        # Backward compatibility for single-session day payload shape.
        morning_session = day_payload

    afternoon_session = day_payload.get("afternoon_session")
    if not isinstance(afternoon_session, dict):
        afternoon_session = None

    phase = _pick(weekly_doc, ["phase"], "N/A")
    weeks_until_race = _pick(weekly_doc, ["weeks_until_race"], "N/A")

    lines: List[str] = [
        "🏊🚴🏃 <b>Puff Triathlon Coach</b>",
        "",
        f"<b>Date:</b> {date_text}",
        f"<b>Race countdown:</b> {weeks_until_race} weeks away",
        f"<b>Training phase:</b> {phase}",
        "",
    ]

    lines.extend(_format_session_block("🌅 <b>MORNING SESSION</b>", morning_session))
    lines.extend(["", ""])

    if afternoon_session:
        lines.extend(_format_session_block("🌆 <b>AFTERNOON SESSION</b>", afternoon_session))
    else:
        lines.extend(
            [
                "🌆 <b>AFTERNOON SESSION</b>",
                "",
                "Recovery / No scheduled session",
            ]
        )

    return "\n".join(lines).strip()


def run_generate_week_automation(user_id: str = DEFAULT_USER_ID) -> Dict[str, Any]:
    result = generate_weekly_plan_with_memory(user_id=user_id)

    week_id = str(result.get("week_id") or "unknown")
    generated_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

    message = (
        "✅ Weekly Triathlon Training Plan Generated\n\n"
        "Week:\n"
        f"{week_id}\n\n"
        "Sessions planned:\n"
        "7 days\n\n"
        "Generated:\n"
        f"{generated_at}"
    )

    send_message(message)

    return {
        "status": "success",
        "week_id": week_id,
        "generated_at": generated_at,
    }


def run_send_today_automation(user_id: str = DEFAULT_USER_ID) -> Dict[str, Any]:
    tz = _get_user_timezone(user_id)
    now_local = datetime.now(tz)
    week_window = _compute_week_window_for_now(now_local)

    user_ref = _get_user_ref(user_id)
    week_doc = user_ref.collection("weeklyPlans").document(week_window["week_id"]).get()
    if not week_doc.exists:
        raise ValueError(f"No weekly plan found for week_id={week_window['week_id']}")

    weekly_data = week_doc.to_dict() or {}

    # Preferred: day document under weeklyPlans/{weekId}/days/{date}
    day_doc = (
        user_ref
        .collection("weeklyPlans")
        .document(week_window["week_id"])
        .collection("days")
        .document(week_window["today"])
        .get()
    )

    if day_doc.exists:
        day_payload = day_doc.to_dict() or {}
    else:
        day_payload = _find_today_day_payload(
            weekly_doc=weekly_data,
            today_date=week_window["today"],
            day_name=week_window["day_name"],
        )

    if not isinstance(day_payload, dict) or not day_payload:
        raise ValueError(f"No day document found for date={week_window['today']}")

    message = _format_today_message(day_payload, weekly_data, week_window["today"])
    send_message(message)

    return {
        "status": "sent",
        "date": week_window["today"],
        "week_id": week_window["week_id"],
    }


def run_send_week_summary_automation(user_id: str = DEFAULT_USER_ID) -> Dict[str, Any]:
    tz = _get_user_timezone(user_id)
    now_local = datetime.now(tz)
    week_window = _compute_week_window_for_now(now_local)

    user_ref = _get_user_ref(user_id)
    week_doc = user_ref.collection("weeklyPlans").document(week_window["week_id"]).get()
    if not week_doc.exists:
        raise ValueError(f"No weekly plan found for week_id={week_window['week_id']}")

    weekly_data = week_doc.to_dict() or {}
    training_plan = weekly_data.get("training_plan", {})

    overview = ""
    if isinstance(training_plan, dict):
        overview = str(training_plan.get("week_overview") or weekly_data.get("week_overview") or "")
    days = training_plan.get("days", []) if isinstance(training_plan, dict) else []
    if not isinstance(days, list) or not days:
        fallback_days = weekly_data.get("days", [])
        days = fallback_days if isinstance(fallback_days, list) else []

    phase = str(weekly_data.get("phase") or (training_plan.get("phase") if isinstance(training_plan, dict) else "") or "N/A")
    weeks_until_race = str(
        weekly_data.get("weeks_until_race")
        or (training_plan.get("weeks_until_race") if isinstance(training_plan, dict) else "")
        or "N/A"
    )

    lines: List[str] = [
        "🏊🚴🏃 <b>Puff Triathlon Coach</b>",
        "",
        "<b>Week Beginning</b>",
        _format_week_beginning(week_window["week_start"]),
        "",
        "<b>Training Phase</b>",
        phase,
        "",
        f"{weeks_until_race} weeks until Noosa Triathlon",
        "",
        "────────────────────",
        "",
    ]

    for index, day_payload in enumerate(days):
        if not isinstance(day_payload, dict):
            continue

        morning_session = day_payload.get("morning_session")
        afternoon_session = day_payload.get("afternoon_session")
        if not isinstance(morning_session, dict):
            morning_session = None
        if not isinstance(afternoon_session, dict):
            afternoon_session = None

        lines.append(f"<b>{_format_day_heading(day_payload)}</b>")
        lines.append("")

        morning_lines = _format_weekly_session_summary("🌅 Morning", morning_session or {})
        afternoon_lines = _format_weekly_session_summary("🌇 Afternoon", afternoon_session or {})

        if morning_lines:
            lines.extend(morning_lines)
            lines.append("")
        if afternoon_lines:
            lines.extend(afternoon_lines)
            lines.append("")

        if index < len(days) - 1:
            lines.extend(["────────────────────", ""])

    lines.extend(
        [
            "Have a great week!",
            "",
            "I'll send your detailed coaching sessions every morning at 3:00am.",
        ]
    )

    message = "\n".join(lines).strip()

    send_message(message)

    return {
        "status": "sent",
        "week_id": week_window["week_id"],
    }
