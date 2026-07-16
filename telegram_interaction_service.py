"""Telegram interaction workflows for sprint nutrition coaching.

Supports:
- Replace a single meal without regenerating the full week
- Suggest recipes from available ingredients
- Record liked/disliked meals
- Apply feedback to future days only (no full-week regeneration)
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from firebase_admin import firestore as admin_firestore
from google.genai import types

from firestore import USERS_COLLECTION, init_firestore
from gemini import GEMINI_MODEL, _initialize_client, _load_system_prompt


logger = logging.getLogger(__name__)


def _normalize_user_id(user_id: str) -> str:
	if not user_id or not isinstance(user_id, str):
		raise ValueError("user_id must be a non-empty string")
	normalized = user_id.strip()
	if not normalized:
		raise ValueError("user_id must not be blank")
	return normalized


def _normalize_meal_slot(meal_slot: str) -> str:
	if not meal_slot or not isinstance(meal_slot, str):
		raise ValueError("meal_slot must be a non-empty string")
	normalized = meal_slot.strip().lower().replace("-", "_").replace(" ", "_")
	if not normalized:
		raise ValueError("meal_slot must not be blank")
	return normalized


def _normalize_date(value: Optional[str]) -> str:
	if not value:
		return datetime.now().strftime("%Y-%m-%d")
	try:
		datetime.strptime(value, "%Y-%m-%d")
		return value
	except ValueError as e:
		raise ValueError("date must be in YYYY-MM-DD format") from e


def _week_id_for_date(target_date: str) -> str:
	parsed = datetime.strptime(target_date, "%Y-%m-%d").date()
	monday = parsed - timedelta(days=parsed.weekday())
	return monday.strftime("%Y-%m-%d")


def _get_user_ref(user_id: str):
	db = init_firestore()
	return db.collection(USERS_COLLECTION).document(user_id)


def _pick(source: Dict[str, Any], keys: List[str], default: Any = None) -> Any:
	for key in keys:
		value = source.get(key)
		if value is not None and value != "":
			return value
	return default


def _coerce_number(value: Any) -> Optional[float]:
	if isinstance(value, (int, float)):
		return float(value)
	if value is None:
		return None

	text = str(value).strip()
	if not text:
		return None

	digits = ""
	for ch in text:
		if ch.isdigit() or ch in {".", "-"}:
			digits += ch
		elif digits:
			break

	if not digits:
		return None

	try:
		return float(digits)
	except ValueError:
		return None


def _compute_day_totals_from_meals(meals: Dict[str, Any]) -> Dict[str, float]:
	totals: Dict[str, float] = {
		"calories": 0.0,
		"protein_g": 0.0,
		"carbohydrates_g": 0.0,
		"fat_g": 0.0,
	}

	if not isinstance(meals, dict):
		return totals

	for meal in meals.values():
		if not isinstance(meal, dict):
			continue
		for key in ["calories", "protein_g", "carbohydrates_g", "fat_g"]:
			value = _coerce_number(meal.get(key))
			if value is not None:
				totals[key] += value

	return totals


def _compute_weekly_totals_from_days(days: Any) -> Dict[str, float]:
	totals: Dict[str, float] = {
		"calories": 0.0,
		"protein_g": 0.0,
		"carbohydrates_g": 0.0,
		"fat_g": 0.0,
	}

	if not isinstance(days, list):
		return totals

	for day in days:
		if not isinstance(day, dict):
			continue
		daily_totals = day.get("daily_totals", {})
		if not isinstance(daily_totals, dict):
			continue
		for key in ["calories", "protein_g", "carbohydrates_g", "fat_g"]:
			value = _coerce_number(daily_totals.get(key))
			if value is not None:
				totals[key] += value

	return totals


def _normalize_recipe_ingredients(items: Any) -> List[Dict[str, Any]]:
	if not isinstance(items, list):
		return []

	normalized: List[Dict[str, Any]] = []
	for item in items:
		if isinstance(item, dict):
			name = _pick(item, ["name", "ingredient", "item", "food", "description"], "Ingredient")
			qty = _pick(item, ["quantity_g_ml", "quantity", "amount", "grams", "serving"], 0)
			normalized.append({"name": str(name), "quantity_g_ml": qty})
		else:
			normalized.append({"name": str(item), "quantity_g_ml": 0})

	return normalized


def _recipe_to_meal_payload(recipe: Dict[str, Any], fallback_slot: str) -> Dict[str, Any]:
	if not isinstance(recipe, dict):
		raise ValueError("recipe must be an object")

	macros = recipe.get("macros", {})
	if not isinstance(macros, dict):
		macros = {}

	calories = _pick(macros, ["calories", "kcal"], _pick(recipe, ["calories", "kcal"], None))
	protein = _pick(macros, ["protein_g", "protein", "protein_grams"], _pick(recipe, ["protein_g", "protein"], None))
	carbs = _pick(macros, ["carbohydrates_g", "carbs_g", "carbohydrates", "carbs"], _pick(recipe, ["carbohydrates_g", "carbs"], None))
	fat = _pick(macros, ["fat_g", "fat", "fats"], _pick(recipe, ["fat_g", "fat"], None))

	for macro_name, macro_value in {
		"calories": calories,
		"protein_g": protein,
		"carbohydrates_g": carbs,
		"fat_g": fat,
	}.items():
		if _coerce_number(macro_value) is None:
			raise ValueError(f"Recipe macro '{macro_name}' must be numeric for slot persistence")

	return {
		"meal_name": _pick(recipe, ["recipe_name", "meal_name", "name", "title"], fallback_slot.replace("_", " ").title()),
		"ingredients": _normalize_recipe_ingredients(recipe.get("ingredients", [])),
		"calories": float(_coerce_number(calories) or 0),
		"protein_g": float(_coerce_number(protein) or 0),
		"carbohydrates_g": float(_coerce_number(carbs) or 0),
		"fat_g": float(_coerce_number(fat) or 0),
	}


def _safe_doc_data(doc: Any) -> Dict[str, Any]:
	if not doc or not getattr(doc, "exists", False):
		return {}
	data = doc.to_dict()
	return data if isinstance(data, dict) else {}


def _load_feedback_context(user_ref: Any) -> Dict[str, Any]:
	profile = _safe_doc_data(user_ref.collection("profile").document("current").get())
	nutrition_targets = _safe_doc_data(user_ref.collection("nutritionTargets").document("current").get())
	preferences = _safe_doc_data(user_ref.collection("preferences").document("current").get())
	training_plan = _safe_doc_data(user_ref.collection("trainingPlans").document("current").get())

	favourites: List[Dict[str, Any]] = []
	disliked: List[Dict[str, Any]] = []
	for doc in user_ref.collection("favoriteMeals").stream():
		row = doc.to_dict() or {}
		if isinstance(row, dict):
			favourites.append(row)

	for doc in user_ref.collection("dislikedMeals").stream():
		row = doc.to_dict() or {}
		if isinstance(row, dict):
			disliked.append(row)

	feedback_rows: List[Dict[str, Any]] = []
	query = (
		user_ref.collection("feedbackHistory")
		.order_by("created_at", direction=admin_firestore.Query.DESCENDING)
		.limit(30)
	)
	for doc in query.stream():
		row = doc.to_dict() or {}
		if isinstance(row, dict):
			feedback_rows.append(row)

	return {
		"profile": profile,
		"nutrition_targets": nutrition_targets,
		"preferences": preferences,
		"training_plan": training_plan,
		"favourites": favourites,
		"disliked": disliked,
		"feedback_history": feedback_rows,
	}


def _load_week_and_day(user_ref: Any, target_date: str) -> Tuple[Any, Dict[str, Any], Dict[str, Any], int]:
	week_id = _week_id_for_date(target_date)
	weekly_ref = user_ref.collection("weeklyPlans").document(week_id)
	weekly_doc = weekly_ref.get()

	if not weekly_doc.exists:
		raise ValueError(f"No weekly plan found for week_id={week_id}")

	weekly_data = weekly_doc.to_dict() or {}
	if not isinstance(weekly_data, dict):
		weekly_data = {}

	day_doc = weekly_ref.collection("days").document(target_date).get()
	if day_doc.exists:
		day_payload = day_doc.to_dict() or {}
		if not isinstance(day_payload, dict):
			day_payload = {}
	else:
		day_payload = {}

	meal_plan = weekly_data.get("meal_plan", {})
	days = meal_plan.get("days", []) if isinstance(meal_plan, dict) else []
	if not isinstance(days, list):
		days = []

	day_index = -1
	if not day_payload:
		for idx, day in enumerate(days):
			if not isinstance(day, dict):
				continue
			if day.get("date") == target_date:
				day_payload = dict(day)
				day_index = idx
				break
	else:
		for idx, day in enumerate(days):
			if isinstance(day, dict) and day.get("date") == target_date:
				day_index = idx
				break

	if not day_payload:
		raise ValueError(f"No day plan found for date={target_date}")

	if "date" not in day_payload:
		day_payload["date"] = target_date

	return weekly_ref, weekly_data, day_payload, day_index


def _generate_replacement_meal(
	meal_slot: str,
	day_payload: Dict[str, Any],
	feedback_context: Dict[str, Any],
	reason: str,
	available_ingredients: Optional[List[str]] = None,
) -> Dict[str, Any]:
	system_prompt = _load_system_prompt()
	client = _initialize_client()

	meal_slot = _normalize_meal_slot(meal_slot)
	meals = day_payload.get("meals", {})
	if not isinstance(meals, dict):
		meals = {}

	current_meal = meals.get(meal_slot, {})
	if not isinstance(current_meal, dict):
		current_meal = {}

	context_payload = {
		"day_payload": day_payload,
		"meal_slot": meal_slot,
		"current_meal": current_meal,
		"feedback_context": feedback_context,
		"available_ingredients": available_ingredients or [],
		"reason": reason,
	}

	user_prompt = (
		"Generate a replacement meal for ONE slot only.\n"
		"You are updating an existing weekly sprint nutrition plan.\n"
		"Do not regenerate the full week.\n\n"
		"INPUT CONTEXT JSON:\n"
		f"{json.dumps(context_payload, ensure_ascii=False, indent=2)}\n\n"
		"RULES:\n"
		"1) Respect dislikes/allergies/exclusions and recent feedback.\n"
		"2) Keep this replacement aligned to the day training demand and daily targets.\n"
		"3) Prefer available_ingredients when provided.\n"
		"4) Return ONLY valid JSON for the replacement meal object.\n"
		"5) Required keys: meal_name, ingredients, calories, protein_g, carbohydrates_g, fat_g.\n"
		"6) ingredients must be a list of objects with name and quantity_g_ml.\n"
		"7) Do not include markdown or prose.\n"
	)

	response = client.models.generate_content(
		model=GEMINI_MODEL,
		contents=[system_prompt, user_prompt],
		config=types.GenerateContentConfig(response_mime_type="application/json"),
	)

	if not getattr(response, "text", None):
		raise ValueError("Gemini returned an empty replacement meal response")

	replacement = json.loads(str(response.text).strip())
	if not isinstance(replacement, dict):
		raise ValueError("Replacement meal response must be a JSON object")

	required = ["meal_name", "ingredients", "calories", "protein_g", "carbohydrates_g", "fat_g"]
	missing = [k for k in required if k not in replacement]
	if missing:
		raise ValueError(f"Replacement meal is missing required keys: {', '.join(missing)}")

	ingredients = replacement.get("ingredients", [])
	if not isinstance(ingredients, list):
		raise ValueError("Replacement meal ingredients must be a list")

	for idx, ingredient in enumerate(ingredients):
		if not isinstance(ingredient, dict):
			raise ValueError(f"Replacement meal ingredient #{idx + 1} must be an object")
		if not ingredient.get("name"):
			raise ValueError(f"Replacement meal ingredient #{idx + 1} is missing name")
		if ingredient.get("quantity_g_ml") is None:
			ingredient["quantity_g_ml"] = _pick(ingredient, ["quantity", "amount", "grams", "serving"], 0)

	for macro_key in ["calories", "protein_g", "carbohydrates_g", "fat_g"]:
		if _coerce_number(replacement.get(macro_key)) is None:
			raise ValueError(f"Replacement meal macro '{macro_key}' must be numeric")

	return replacement


def replace_meal_for_date(
	user_id: str,
	target_date: Optional[str],
	meal_slot: str,
	reason: str = "athlete_request",
	available_ingredients: Optional[List[str]] = None,
) -> Dict[str, Any]:
	"""Replace one meal slot for a specific date without regenerating a full week."""
	normalized_user = _normalize_user_id(user_id)
	normalized_date = _normalize_date(target_date)
	normalized_slot = _normalize_meal_slot(meal_slot)

	user_ref = _get_user_ref(normalized_user)
	feedback_context = _load_feedback_context(user_ref)
	weekly_ref, weekly_data, day_payload, day_index = _load_week_and_day(user_ref, normalized_date)

	meals = day_payload.get("meals", {})
	if not isinstance(meals, dict):
		meals = {}

	previous_meal = meals.get(normalized_slot, {})
	if not isinstance(previous_meal, dict):
		previous_meal = {}

	replacement = _generate_replacement_meal(
		meal_slot=normalized_slot,
		day_payload=day_payload,
		feedback_context=feedback_context,
		reason=reason,
		available_ingredients=available_ingredients,
	)

	meals[normalized_slot] = replacement
	day_payload["meals"] = meals
	day_payload["daily_totals"] = _compute_day_totals_from_meals(meals)
	day_payload["updated_at"] = admin_firestore.SERVER_TIMESTAMP
	weekly_ref.collection("days").document(normalized_date).set(day_payload, merge=True)

	meal_plan = weekly_data.get("meal_plan", {})
	if not isinstance(meal_plan, dict):
		meal_plan = {}

	days = meal_plan.get("days", [])
	if not isinstance(days, list):
		days = []

	if day_index >= 0 and day_index < len(days) and isinstance(days[day_index], dict):
		days[day_index]["meals"] = meals
		days[day_index]["daily_totals"] = _compute_day_totals_from_meals(meals)
		days[day_index]["updated_at"] = admin_firestore.SERVER_TIMESTAMP
	else:
		matched = False
		for day in days:
			if isinstance(day, dict) and day.get("date") == normalized_date:
				day["meals"] = meals
				day["daily_totals"] = _compute_day_totals_from_meals(meals)
				day["updated_at"] = admin_firestore.SERVER_TIMESTAMP
				matched = True
				break
		if not matched:
			days.append(day_payload)

	meal_plan["days"] = days
	weekly_ref.set(
		{
			"meal_plan": meal_plan,
			"days": days,
			"weekly_totals": _compute_weekly_totals_from_days(days),
			"updated_at": admin_firestore.SERVER_TIMESTAMP,
		},
		merge=True,
	)

	return {
		"status": "success",
		"user_id": normalized_user,
		"date": normalized_date,
		"meal_slot": normalized_slot,
		"previous_meal": previous_meal,
		"replacement_meal": replacement,
		"week_id": _week_id_for_date(normalized_date),
		"updated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
	}


def suggest_recipe_from_ingredients(
	user_id: str,
	ingredients: List[str],
	meal_slot: Optional[str] = None,
) -> Dict[str, Any]:
	"""Suggest one recipe using provided ingredients and athlete context."""
	normalized_user = _normalize_user_id(user_id)
	cleaned_ingredients = [str(i).strip() for i in ingredients if str(i).strip()]
	if not cleaned_ingredients:
		raise ValueError("ingredients must include at least one non-empty item")

	user_ref = _get_user_ref(normalized_user)
	feedback_context = _load_feedback_context(user_ref)

	system_prompt = _load_system_prompt()
	client = _initialize_client()

	payload = {
		"ingredients_available": cleaned_ingredients,
		"meal_slot": _normalize_meal_slot(meal_slot) if meal_slot else None,
		"feedback_context": feedback_context,
	}

	user_prompt = (
		"Suggest one sprint-nutrition recipe using the available ingredients.\n"
		"Respect dislikes/allergies and preferences from context.\n"
		"Return ONLY valid JSON, no markdown.\n"
		"Required keys: recipe_name, meal_slot, ingredients, steps, macros, why_it_fits.\n"
		"macros keys: calories, protein_g, carbohydrates_g, fat_g.\n\n"
		"INPUT JSON:\n"
		f"{json.dumps(payload, ensure_ascii=False, indent=2)}"
	)

	response = client.models.generate_content(
		model=GEMINI_MODEL,
		contents=[system_prompt, user_prompt],
		config=types.GenerateContentConfig(response_mime_type="application/json"),
	)

	if not getattr(response, "text", None):
		raise ValueError("Gemini returned an empty recipe response")

	recipe = json.loads(str(response.text).strip())
	if not isinstance(recipe, dict):
		raise ValueError("Recipe response must be a JSON object")

	required = ["recipe_name", "ingredients", "steps", "macros", "why_it_fits"]
	missing = [k for k in required if k not in recipe]
	if missing:
		raise ValueError(f"Recipe response missing required keys: {', '.join(missing)}")

	applied_to_slot: Dict[str, Any] = {"updated": False}
	if meal_slot:
		normalized_slot = _normalize_meal_slot(meal_slot)
		target_date = datetime.now().strftime("%Y-%m-%d")
		weekly_ref, weekly_data, day_payload, day_index = _load_week_and_day(user_ref, target_date)
		meal_payload = _recipe_to_meal_payload(recipe, normalized_slot)

		meals = day_payload.get("meals", {})
		if not isinstance(meals, dict):
			meals = {}
		previous_meal = meals.get(normalized_slot, {})
		if not isinstance(previous_meal, dict):
			previous_meal = {}

		meals[normalized_slot] = meal_payload
		day_payload["meals"] = meals
		day_payload["daily_totals"] = _compute_day_totals_from_meals(meals)
		day_payload["updated_at"] = admin_firestore.SERVER_TIMESTAMP
		weekly_ref.collection("days").document(target_date).set(day_payload, merge=True)

		meal_plan = weekly_data.get("meal_plan", {})
		if not isinstance(meal_plan, dict):
			meal_plan = {}
		days = meal_plan.get("days", [])
		if not isinstance(days, list):
			days = []

		if day_index >= 0 and day_index < len(days) and isinstance(days[day_index], dict):
			days[day_index]["meals"] = meals
			days[day_index]["daily_totals"] = _compute_day_totals_from_meals(meals)
			days[day_index]["updated_at"] = admin_firestore.SERVER_TIMESTAMP
		else:
			matched = False
			for day in days:
				if isinstance(day, dict) and day.get("date") == target_date:
					day["meals"] = meals
					day["daily_totals"] = _compute_day_totals_from_meals(meals)
					day["updated_at"] = admin_firestore.SERVER_TIMESTAMP
					matched = True
					break
			if not matched:
				days.append(day_payload)

		meal_plan["days"] = days
		weekly_ref.set(
			{
				"meal_plan": meal_plan,
				"days": days,
				"weekly_totals": _compute_weekly_totals_from_days(days),
				"updated_at": admin_firestore.SERVER_TIMESTAMP,
			},
			merge=True,
		)

		applied_to_slot = {
			"updated": True,
			"date": target_date,
			"week_id": _week_id_for_date(target_date),
			"meal_slot": normalized_slot,
			"previous_meal": previous_meal,
		}

	return {
		"status": "success",
		"user_id": normalized_user,
		"recipe": recipe,
		"applied_to_slot": applied_to_slot,
	}


def _normalize_meal_name(meal_name: str) -> str:
	cleaned = " ".join(str(meal_name).strip().lower().split())
	if not cleaned:
		raise ValueError("meal_name must be a non-empty string")
	return cleaned


def _upsert_feedback_bucket(
	user_ref: Any,
	collection_name: str,
	meal_name: str,
	meal_slot: Optional[str],
	note: Optional[str],
) -> None:
	normalized_name = _normalize_meal_name(meal_name)
	doc_id = normalized_name.replace(" ", "_")[:120]
	ref = user_ref.collection(collection_name).document(doc_id)
	current = ref.get().to_dict() if ref.get().exists else {}
	count = int((current or {}).get("count", 0)) + 1

	payload = {
		"meal_name": meal_name.strip(),
		"meal_name_normalized": normalized_name,
		"meal_slot": _normalize_meal_slot(meal_slot) if meal_slot else None,
		"last_note": note.strip() if isinstance(note, str) and note.strip() else None,
		"count": count,
		"updated_at": admin_firestore.SERVER_TIMESTAMP,
	}
	ref.set(payload, merge=True)


def record_meal_feedback(
	user_id: str,
	meal_name: str,
	sentiment: str,
	meal_slot: Optional[str] = None,
	note: Optional[str] = None,
	as_of_date: Optional[str] = None,
	apply_to_future: bool = True,
) -> Dict[str, Any]:
	"""Record like/dislike feedback and optionally update future meals only."""
	normalized_user = _normalize_user_id(user_id)
	normalized_sentiment = str(sentiment).strip().lower()
	if normalized_sentiment not in {"liked", "disliked"}:
		raise ValueError("sentiment must be either 'liked' or 'disliked'")

	normalized_date = _normalize_date(as_of_date)
	normalized_name = _normalize_meal_name(meal_name)
	normalized_slot = _normalize_meal_slot(meal_slot) if meal_slot else None

	user_ref = _get_user_ref(normalized_user)
	feedback_id = uuid.uuid4().hex

	payload = {
		"feedback_id": feedback_id,
		"meal_name": meal_name.strip(),
		"meal_name_normalized": normalized_name,
		"sentiment": normalized_sentiment,
		"meal_slot": normalized_slot,
		"note": note.strip() if isinstance(note, str) and note.strip() else None,
		"as_of_date": normalized_date,
		"created_at": admin_firestore.SERVER_TIMESTAMP,
		"source": "telegram",
	}

	user_ref.collection("feedbackHistory").document(feedback_id).set(payload, merge=True)

	if normalized_sentiment == "liked":
		_upsert_feedback_bucket(user_ref, "favoriteMeals", meal_name, normalized_slot, note)
	else:
		_upsert_feedback_bucket(user_ref, "dislikedMeals", meal_name, normalized_slot, note)

	applied_summary: Dict[str, Any] = {"status": "skipped", "updated_dates": 0}
	if apply_to_future:
		applied_summary = apply_feedback_to_future_plans(
			user_id=normalized_user,
			as_of_date=normalized_date,
		)

	return {
		"status": "success",
		"feedback_id": feedback_id,
		"user_id": normalized_user,
		"meal_name": meal_name.strip(),
		"sentiment": normalized_sentiment,
		"applied_to_future": apply_to_future,
		"future_adjustment": applied_summary,
	}


def apply_feedback_to_future_plans(
	user_id: str,
	as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
	"""Apply dislike feedback by replacing matching meals on future days only."""
	normalized_user = _normalize_user_id(user_id)
	start_date = _normalize_date(as_of_date)
	user_ref = _get_user_ref(normalized_user)

	disliked_names: set[str] = set()
	for doc in user_ref.collection("dislikedMeals").stream():
		row = doc.to_dict() or {}
		if not isinstance(row, dict):
			continue
		name = row.get("meal_name_normalized") or row.get("meal_name")
		if isinstance(name, str) and name.strip():
			disliked_names.add(_normalize_meal_name(name))

	if not disliked_names:
		return {
			"status": "no-op",
			"reason": "no_disliked_meals_recorded",
			"updated_dates": 0,
		}

	week_id = _week_id_for_date(start_date)
	week_ref = user_ref.collection("weeklyPlans").document(week_id)
	week_doc = week_ref.get()
	if not week_doc.exists:
		return {
			"status": "no-op",
			"reason": f"no_weekly_plan_for_{week_id}",
			"updated_dates": 0,
		}

	weekly_data = week_doc.to_dict() or {}
	meal_plan = weekly_data.get("meal_plan", {})
	days = meal_plan.get("days", []) if isinstance(meal_plan, dict) else []
	if not isinstance(days, list):
		days = []

	start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
	feedback_context = _load_feedback_context(user_ref)

	updated_dates: set[str] = set()
	updated_slots = 0

	for day in days:
		if not isinstance(day, dict):
			continue
		day_date = day.get("date")
		if not isinstance(day_date, str):
			continue
		try:
			parsed_day = datetime.strptime(day_date, "%Y-%m-%d").date()
		except ValueError:
			continue

		if parsed_day < start_dt:
			continue

		meals = day.get("meals", {})
		if not isinstance(meals, dict):
			continue

		changed = False
		for slot, meal in meals.items():
			if not isinstance(meal, dict):
				continue

			meal_name = _pick(meal, ["meal_name", "name", "title"], "")
			if not isinstance(meal_name, str) or not meal_name.strip():
				continue

			normalized_name = _normalize_meal_name(meal_name)
			if normalized_name not in disliked_names:
				continue

			replacement = _generate_replacement_meal(
				meal_slot=slot,
				day_payload=day,
				feedback_context=feedback_context,
				reason="feedback_dislike_auto_adjustment",
				available_ingredients=None,
			)
			meals[slot] = replacement
			changed = True
			updated_slots += 1

		if changed:
			day["meals"] = meals
			day["daily_totals"] = _compute_day_totals_from_meals(meals)
			day["updated_at"] = admin_firestore.SERVER_TIMESTAMP
			updated_dates.add(day_date)
			week_ref.collection("days").document(day_date).set(day, merge=True)

	if updated_dates:
		meal_plan["days"] = days
		week_ref.set(
			{
				"meal_plan": meal_plan,
				"days": days,
				"weekly_totals": _compute_weekly_totals_from_days(days),
				"updated_at": admin_firestore.SERVER_TIMESTAMP,
			},
			merge=True,
		)

	return {
		"status": "success",
		"week_id": week_id,
		"updated_dates": len(updated_dates),
		"updated_slots": updated_slots,
		"dates": sorted(updated_dates),
	}


def parse_ingredients_text(text: str) -> List[str]:
	"""Parse comma-separated ingredient text into a normalized list."""
	if not text or not isinstance(text, str):
		return []
	return [chunk.strip() for chunk in text.split(",") if chunk.strip()]


def build_replacement_message(payload: Dict[str, Any]) -> str:
	"""Human-readable Telegram message for a successful meal replacement."""
	meal = payload.get("replacement_meal", {})
	if not isinstance(meal, dict):
		meal = {}

	slot = str(payload.get("meal_slot") or "meal").replace("_", " ").title()
	date_str = str(payload.get("date") or "")
	meal_name = str(meal.get("meal_name") or "Replacement Meal")
	calories = meal.get("calories", "N/A")
	protein = meal.get("protein_g", "N/A")
	carbs = meal.get("carbohydrates_g", "N/A")
	fat = meal.get("fat_g", "N/A")

	lines = [
		"<b>🔁 Meal Replaced</b>",
		"",
		f"<b>Date:</b> {date_str}",
		f"<b>Slot:</b> {slot}",
		"",
		f"<b>New Meal:</b> {meal_name}",
		f"{calories} kcal | {protein}g Protein | {carbs}g Carbs | {fat}g Fat",
		"",
		"<b>Ingredients:</b>",
	]

	ingredients = meal.get("ingredients", [])
	if isinstance(ingredients, list) and ingredients:
		for ingredient in ingredients:
			if isinstance(ingredient, dict):
				name = _pick(ingredient, ["name", "item", "food"], "Ingredient")
				qty = _pick(ingredient, ["quantity_g_ml", "quantity", "amount", "grams", "serving"], "")
				lines.append(f"• {qty} {name}".strip())
			else:
				lines.append(f"• {ingredient}")
	else:
		lines.append("• No ingredients listed")

	return "\n".join(lines).strip()
