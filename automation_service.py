"""
Automation business logic for scheduled nutrition coach workflows.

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

    timezone_name = "UTC"
    user_doc = user_ref.get()
    if user_doc.exists:
        root_data = user_doc.to_dict() or {}
        timezone_name = str(root_data.get("timezone") or "UTC")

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

    # Preferred source: meal_plan.days[]
    meal_plan = weekly_doc.get("meal_plan", {})
    days = []
    if isinstance(meal_plan, dict) and isinstance(meal_plan.get("days"), list):
        days = meal_plan.get("days", [])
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


def _format_today_message(day_payload: Dict[str, Any]) -> str:
    training_type = _pick(day_payload, ["training_type", "training", "session_type"], "Recovery / Rest")

    targets = day_payload.get("daily_targets", {})
    if not isinstance(targets, dict):
        targets = {}

    calories_target = _pick(targets, ["calories", "kcal", "calories_target"])
    protein_target = _pick(targets, ["protein_g", "protein", "protein_grams"])
    carbs_target = _pick(targets, ["carbohydrates_g", "carbs_g", "carbohydrates", "carbs", "carbohydrate_g"])
    fat_target = _pick(targets, ["fat_g", "fat", "fats"])

    meal_emoji = {
        "breakfast": "🥣",
        "morning_tea": "🍎",
        "lunch": "🍗",
        "pre_training_snack": "⚡",
        "post_training_recovery_shake": "🥤",
        "dinner": "🍽️",
    }

    meal_labels = {
        "breakfast": "Breakfast",
        "morning_tea": "Morning Tea",
        "lunch": "Lunch",
        "pre_training_snack": "Pre-Training Snack",
        "post_training_recovery_shake": "Post-Training Recovery Shake",
        "dinner": "Dinner",
    }

    lines: List[str] = [
        "<b>🍽️ Today's Sprint Nutrition Plan</b>",
        "",
        "<b>🏃 Training:</b>",
        f"{training_type}",
        "",
        "<b>🎯 Daily Targets:</b>",
        f"{calories_target} kcal | {protein_target}g Protein | {carbs_target}g Carbs | {fat_target}g Fat",
        "",
    ]

    meals = day_payload.get("meals", {})
    if isinstance(meals, list):
        # Convert list to indexed keys when slot labels are unavailable.
        meals = {f"meal_{idx+1}": item for idx, item in enumerate(meals) if isinstance(item, dict)}

    if not isinstance(meals, dict):
        meals = {}

    ordered_slots = [
        "breakfast",
        "morning_tea",
        "lunch",
        "pre_training_snack",
        "post_training_recovery_shake",
        "dinner",
    ]

    used_slots = set()
    for slot in ordered_slots + [k for k in meals.keys() if k not in ordered_slots]:
        meal = meals.get(slot)
        if not isinstance(meal, dict):
            continue
        if slot in used_slots:
            continue
        used_slots.add(slot)

        title = _pick(meal, ["meal_name", "name", "title"], slot.replace("_", " ").title())
        emoji = meal_emoji.get(slot, "🍴")
        label = meal_labels.get(slot, slot.replace("_", " ").title())

        lines.append(f"<b>{emoji} {label}: {title}</b>")
        lines.append("")
        lines.append("<b>The Plate:</b>")

        ingredients = meal.get("ingredients", [])
        if not isinstance(ingredients, list):
            ingredients = []

        if ingredients:
            for ingredient in ingredients:
                if isinstance(ingredient, dict):
                    ing_name = _pick(ingredient, ["name", "item", "food", "ingredient", "description"], "Ingredient")
                    ing_qty = _pick(ingredient, ["quantity_g_ml", "quantity", "amount", "grams", "serving"], "")
                    if ing_qty:
                        lines.append(f"• {ing_qty} {ing_name}")
                    else:
                        lines.append(f"• {ing_name}")
                else:
                    lines.append(f"• {ingredient}")
        else:
            lines.append("• No ingredients provided")

        calories = _pick(meal, ["calories", "kcal", "calories_target"])
        protein = _pick(meal, ["protein_g", "protein", "protein_grams"])
        carbs = _pick(meal, ["carbohydrates_g", "carbs_g", "carbohydrates", "carbs", "carbohydrate_g"])
        fat = _pick(meal, ["fat_g", "fat", "fats"])

        lines.append("")
        lines.append("<b>Macros:</b>")
        lines.append(f"{calories} kcal | {protein}g Protein | {carbs}g Carbs | {fat}g Fat")
        lines.append("")

    daily_totals = day_payload.get("daily_totals", {})
    if not isinstance(daily_totals, dict):
        daily_totals = {}

    lines.append("<b>📊 Daily Summary:</b>")
    lines.append("")
    lines.append(f"<b>Total Calories:</b> {_pick(daily_totals, ['calories', 'kcal'], 'N/A')} kcal")
    lines.append(f"<b>Total Protein:</b> {_pick(daily_totals, ['protein_g', 'protein'], 'N/A')}g")
    lines.append(f"<b>Total Carbohydrates:</b> {_pick(daily_totals, ['carbohydrates_g', 'carbs_g', 'carbohydrates', 'carbs'], 'N/A')}g")
    lines.append(f"<b>Total Fat:</b> {_pick(daily_totals, ['fat_g', 'fat', 'fats'], 'N/A')}g")
    lines.append("")

    fueling = _pick(day_payload, ["fueling_strategy", "fueling_explanation", "strategy", "coach_note", "notes"], "")
    if fueling:
        lines.append("<b>⚡ Fueling Strategy:</b>")
        lines.append(f"{fueling}")

    return "\n".join(lines).strip()


def _summarize_shopping_list(shopping_list: Dict[str, Any]) -> str:
    if not isinstance(shopping_list, dict):
        return "No shopping list available"

    lines: List[str] = []
    total_items = 0
    for category, items in shopping_list.items():
        if isinstance(items, list):
            count = len(items)
            total_items += count
            lines.append(f"• {str(category).title()}: {count} items")

    if not lines:
        return "No shopping list available"

    return f"Total items: {total_items}\n" + "\n".join(lines)


def run_generate_week_automation(user_id: str = DEFAULT_USER_ID) -> Dict[str, Any]:
    result = generate_weekly_plan_with_memory(user_id=user_id)

    week_id = str(result.get("week_id") or "unknown")
    generated_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

    message = (
        "✅ Weekly Sprint Nutrition Plan Generated\n\n"
        "Week:\n"
        f"{week_id}\n\n"
        "Meals planned:\n"
        "7 days\n\n"
        "Shopping list:\n"
        "Ready\n\n"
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

    message = _format_today_message(day_payload)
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
    meal_plan = weekly_data.get("meal_plan", {})

    overview = {}
    if isinstance(meal_plan, dict):
        overview = meal_plan.get("weekly_overview") or weekly_data.get("weekly_overview") or {}
    if not isinstance(overview, dict):
        overview = {}

    weekly_totals = {}
    if isinstance(meal_plan, dict):
        weekly_totals = meal_plan.get("weekly_totals") or weekly_data.get("weekly_totals") or {}
    if not isinstance(weekly_totals, dict):
        weekly_totals = {}

    shopping_list = {}
    if isinstance(meal_plan, dict):
        shopping_list = meal_plan.get("shopping_list") or weekly_data.get("shopping_list") or {}
    if not isinstance(shopping_list, dict):
        shopping_list = {}

    training_overview = overview.get("training_overview") or overview.get("training_focus") or "Sprint + strength microcycle"
    weekly_calorie_target = (
        weekly_totals.get("total_weekly_calories")
        or weekly_totals.get("weekly_calories")
        or weekly_totals.get("total_calories")
        or "N/A"
    )
    nutrition_focus = overview.get("nutrition_focus") or "Fuel quality sessions, support body recomposition, maintain protein targets"
    recovery_priorities = overview.get("recovery_priorities") or "Sleep quality, hydration, post-session glycogen + protein restoration"

    message = (
        "📅 <b>Weekly Sprint Nutrition Overview</b>\n\n"
        f"<b>Week:</b> {week_window['week_start']} to {week_window['week_end']}\n\n"
        f"<b>🏃 Training overview:</b>\n{training_overview}\n\n"
        f"<b>🎯 Weekly calorie target:</b>\n{weekly_calorie_target}\n\n"
        f"<b>🛒 Shopping list summary:</b>\n{_summarize_shopping_list(shopping_list)}\n\n"
        f"<b>🥗 Nutrition focus:</b>\n{nutrition_focus}\n\n"
        f"<b>🧘 Recovery priorities:</b>\n{recovery_priorities}"
    )

    send_message(message)

    return {
        "status": "sent",
        "week_id": week_window["week_id"],
    }
