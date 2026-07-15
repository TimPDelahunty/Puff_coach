"""
Weekly meal plan automation engine with persistent athlete memory.

This service is intentionally separate from API endpoints.
It loads user memory from Firestore, builds Gemini context,
validates the generated plan, and saves both plan + generation metadata.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Tuple

from firebase_admin import firestore as admin_firestore
from google.cloud.exceptions import GoogleCloudError
from google.genai import types

from gemini import GEMINI_MODEL, _initialize_client, _load_system_prompt
from firestore import DEFAULT_USER_ID, USERS_COLLECTION, init_firestore
from firestore_serializer import serialize_firestore_response


logger = logging.getLogger(__name__)

PROMPT_VERSION = "weekly-memory-v1"
DEFAULT_MEAL_SLOTS = [
    "breakfast",
    "morning_tea",
    "lunch",
    "pre_training_snack",
    "post_training_recovery_shake",
    "dinner",
]


class WeeklyGenerationValidationError(ValueError):
    """Raised when the generated weekly plan fails structural/macro validation."""


def _normalize_slot(name: str) -> str:
    return str(name).strip().lower().replace(" ", "_").replace("-", "_")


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


def _load_user_documents(db: admin_firestore.Client, user_id: str) -> Dict[str, Any]:
    user_ref = db.collection(USERS_COLLECTION).document(user_id)

    return {
        "profile": _safe_doc_data(user_ref.collection("profile").document("current").get()),
        "nutrition_targets": _safe_doc_data(user_ref.collection("nutritionTargets").document("current").get()),
        "preferences": _safe_doc_data(user_ref.collection("preferences").document("current").get()),
        "training_plan": _safe_doc_data(user_ref.collection("trainingPlans").document("current").get()),
        "favorites": [
            d.to_dict() or {}
            for d in user_ref.collection("favoriteMeals").stream()
        ],
        "disliked": [
            d.to_dict() or {}
            for d in user_ref.collection("dislikedMeals").stream()
        ],
    }


def _load_meal_history_last_4_weeks(db: admin_firestore.Client, user_id: str) -> List[Dict[str, Any]]:
    user_ref = db.collection(USERS_COLLECTION).document(user_id)
    cutoff = (date.today() - timedelta(days=28)).strftime("%Y-%m-%d")

    query = (
        user_ref.collection("mealHistory")
        .where("date", ">=", cutoff)
        .order_by("date", direction=admin_firestore.Query.DESCENDING)
    )

    rows: List[Dict[str, Any]] = []
    for doc in query.stream():
        item = doc.to_dict() or {}
        if isinstance(item, dict):
            rows.append(item)
    return rows


def _extract_history_signals(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    meal_names: List[str] = []
    ingredient_counter: Counter[str] = Counter()

    for entry in history:
        meals = entry.get("meals", {})
        if isinstance(meals, dict):
            meal_iter = meals.values()
        elif isinstance(meals, list):
            meal_iter = meals
        else:
            meal_iter = []

        for meal in meal_iter:
            if not isinstance(meal, dict):
                continue

            name = meal.get("meal_name") or meal.get("name") or meal.get("title")
            if isinstance(name, str) and name.strip():
                meal_names.append(name.strip())

            ingredients = meal.get("ingredients", [])
            if not isinstance(ingredients, list):
                continue

            for ingredient in ingredients:
                if not isinstance(ingredient, dict):
                    continue
                ing_name = (
                    ingredient.get("name")
                    or ingredient.get("item")
                    or ingredient.get("food")
                    or ingredient.get("ingredient")
                )
                if isinstance(ing_name, str) and ing_name.strip():
                    ingredient_counter[ing_name.strip().lower()] += 1

    recently_used_ingredients = [name for name, _ in ingredient_counter.most_common(40)]

    return {
        "previous_meal_names": meal_names,
        "recently_used_ingredients": recently_used_ingredients,
    }


def _build_generation_context(
    user_id: str,
    user_docs: Dict[str, Any],
    history: List[Dict[str, Any]],
) -> Dict[str, Any]:
    profile = user_docs.get("profile", {})
    nutrition_targets = user_docs.get("nutrition_targets", {})
    preferences = user_docs.get("preferences", {})
    training_plan = user_docs.get("training_plan", {})
    favorites = user_docs.get("favorites", [])
    disliked = user_docs.get("disliked", [])

    history_signals = _extract_history_signals(history)

    favorite_names = []
    for m in favorites:
        if not isinstance(m, dict):
            continue
        name = m.get("meal_name") or m.get("name") or m.get("title")
        if isinstance(name, str) and name.strip():
            favorite_names.append(name.strip())

    disliked_names = []
    for m in disliked:
        if not isinstance(m, dict):
            continue
        name = m.get("meal_name") or m.get("name") or m.get("title")
        if isinstance(name, str) and name.strip():
            disliked_names.append(name.strip())

    return {
        "user_id": user_id,
        "athlete_profile": profile,
        "current_body_weight_kg": profile.get("current_weight_kg"),
        "target_weight_kg": {
            "min": profile.get("target_weight_min_kg"),
            "max": profile.get("target_weight_max_kg"),
        },
        "nutrition_targets": nutrition_targets,
        "training_week": training_plan.get("weekly_structure", {}),
        "periodization_phase": training_plan.get("periodization_phase"),
        "preferences": preferences,
        "previous_meals_eaten": history_signals["previous_meal_names"],
        "favourite_meals": favorite_names,
        "disliked_meals": disliked_names,
        "recently_used_ingredients": history_signals["recently_used_ingredients"],
    }


def _build_user_prompt(context: Dict[str, Any]) -> str:
    context_json = json.dumps(serialize_firestore_response(context), ensure_ascii=False, indent=2)

    return (
        "Generate a weekly sprint nutrition meal plan using this athlete memory context.\n\n"
        "ATHLETE MEMORY CONTEXT (JSON):\n"
        f"{context_json}\n\n"
        "MANDATORY COACHING RULES:\n"
        "1) Avoid repeating meal names from previous_meals_eaten where practical.\n"
        "2) Prioritize favourite_meals whenever they fit targets.\n"
        "3) Strictly avoid disliked_meals and excluded foods/allergies.\n"
        "4) Rotate protein sources across the week (e.g., chicken, fish, beef, eggs, dairy/whey).\n"
        "5) Rotate carbohydrate sources across the week (e.g., oats, rice, fruit, potatoes where suitable).\n"
        "6) Maintain sprint nutrition targets for each day according to training demands.\n"
        "7) Return ONLY valid JSON, no markdown, no prose.\n\n"
        "REQUIRED JSON SHAPE:\n"
        "{\n"
        "  \"weekly_overview\": { ... },\n"
        "  \"days\": [\n"
        "    {\n"
        "      \"date\": \"YYYY-MM-DD\",\n"
        "      \"day_name\": \"Monday\",\n"
        "      \"training_type\": \"...\",\n"
        "      \"daily_targets\": {\n"
        "        \"calories\": number,\n"
        "        \"protein_g\": number,\n"
        "        \"carbohydrates_g\": number,\n"
        "        \"fat_g\": number\n"
        "      },\n"
        "      \"meals\": {\n"
        "        \"breakfast\": {\"meal_name\": \"...\", \"ingredients\": [...], \"calories\": number, \"protein_g\": number, \"carbohydrates_g\": number, \"fat_g\": number},\n"
        "        \"morning_tea\": {...},\n"
        "        \"lunch\": {...},\n"
        "        \"pre_training_snack\": {...},\n"
        "        \"post_training_recovery_shake\": {...},\n"
        "        \"dinner\": {...}\n"
        "      },\n"
        "      \"daily_totals\": {\n"
        "        \"calories\": number,\n"
        "        \"protein_g\": number,\n"
        "        \"carbohydrates_g\": number,\n"
        "        \"fat_g\": number\n"
        "      },\n"
        "      \"fueling_strategy\": \"...\"\n"
        "    }\n"
        "  ],\n"
        "  \"weekly_totals\": { ... },\n"
        "  \"shopping_list\": {\n"
        "    \"protein\": [...],\n"
        "    \"carbohydrates\": [...],\n"
        "    \"vegetables\": [...],\n"
        "    \"fruit\": [...],\n"
        "    \"dairy\": [...],\n"
        "    \"fats\": [...],\n"
        "    \"other\": [...]\n"
        "  }\n"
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


def _call_gemini_with_context(context: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
    system_prompt = _load_system_prompt()
    client = _initialize_client()
    user_prompt = _build_user_prompt(context)

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[system_prompt, user_prompt],
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )

    if not getattr(response, "text", None):
        raise ValueError("Gemini returned an empty response")

    response_text = str(response.text).strip()
    plan = json.loads(response_text)

    if not isinstance(plan, dict):
        raise ValueError("Gemini response JSON is not an object")

    return plan, _extract_token_usage(response), GEMINI_MODEL


def _validate_generated_plan(plan: Dict[str, Any], required_slots: List[str]) -> Dict[str, Any]:
    errors: List[str] = []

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

        if not day.get("date"):
            errors.append(f"{prefix}.date is missing")

        meals = day.get("meals")
        if not isinstance(meals, dict):
            errors.append(f"{prefix}.meals must be an object")
            continue

        present_slots = {_normalize_slot(s) for s in meals.keys()}
        for slot in required_slots:
            if _normalize_slot(slot) not in present_slots:
                errors.append(f"{prefix}.meals missing slot: {slot}")

        calc = {"calories": 0.0, "protein_g": 0.0, "carbohydrates_g": 0.0, "fat_g": 0.0}
        for meal_key, meal in meals.items():
            if not isinstance(meal, dict):
                errors.append(f"{prefix}.meals.{meal_key} must be an object")
                continue

            for macro_key in calc.keys():
                value = _coerce_number(meal.get(macro_key))
                if value is None:
                    errors.append(f"{prefix}.meals.{meal_key}.{macro_key} missing or non-numeric")
                    continue
                calc[macro_key] += value

        totals = day.get("daily_totals") or day.get("daily_targets") or {}
        if not isinstance(totals, dict):
            totals = {}

        for macro_key, computed in calc.items():
            declared = _coerce_number(totals.get(macro_key))
            if declared is None:
                errors.append(f"{prefix}.{macro_key} not declared in daily_totals/daily_targets")
                continue
            if abs(declared - computed) > 5.0:
                errors.append(
                    f"{prefix}.{macro_key} mismatch: declared={declared:.1f}, computed={computed:.1f}"
                )

    shopping = plan.get("shopping_list")
    if not isinstance(shopping, dict) or not shopping:
        errors.append("shopping_list missing or empty")

    if errors:
        raise WeeklyGenerationValidationError("; ".join(errors))

    return {
        "valid": True,
        "days": len(days),
        "required_slots": required_slots,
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
    Generate and persist a weekly meal plan using athlete memory data.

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
        history = _load_meal_history_last_4_weeks(db, user_id)
        context = _build_generation_context(user_id=user_id, user_docs=user_docs, history=history)

        preferences = user_docs.get("preferences", {})
        raw_slots = preferences.get("preferred_daily_structure")
        required_slots = [
            _normalize_slot(slot)
            for slot in raw_slots
            if isinstance(slot, str) and slot.strip()
        ] if isinstance(raw_slots, list) else []
        if not required_slots:
            required_slots = DEFAULT_MEAL_SLOTS

        plan, token_usage, model_name = _call_gemini_with_context(context)
        validation_summary = _validate_generated_plan(plan, required_slots)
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
            "meal_plan": plan,
            "days": plan.get("days", []),
            "weekly_overview": plan.get("weekly_overview", {}),
            "weekly_totals": plan.get("weekly_totals", {}),
            "shopping_list": plan.get("shopping_list", {}),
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
