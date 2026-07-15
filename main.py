"""
Main FastAPI application entry point.
Handles all HTTP endpoints for Cloud Run deployment.

Production-ready with:
- API key authentication for protected endpoints
- Comprehensive startup validation
- Cloud Run compatibility (reads PORT env var)
- Full logging of requests and errors
"""

import logging
import re
from datetime import datetime, timezone
from typing import Dict, Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from gemini import generate_weekly_meal_plan
from firestore import (
    save_weekly_plan,
    get_weekly_plan,
    init_firestore,
    initialize_user_data_architecture,
)
from automation_service import (
    run_generate_week_automation,
    run_send_today_automation,
    run_send_week_summary_automation,
)
from firestore_serializer import serialize_firestore_response
from automation_auth import validate_automation_request
from telegram_bot import send_message
from config import (
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    GEMINI_API_KEY,
    API_SECRET_KEY,
    AUTOMATION_SECRET,
    ENVIRONMENT,
    PORT,
)


# Configure logging with timestamp and level
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Initialize FastAPI application
app = FastAPI(
    title="AI Sprint Nutrition Planner",
    description="Meal planning automation powered by Google Gemini",
    version="1.0.0",
)


def _require_api_key(request: Request) -> None:
    """
    Validate API key if authentication is enabled.
    
    If API_SECRET_KEY is empty, authentication is disabled (for local development).
    Otherwise, validates X-API-Key header against API_SECRET_KEY.
    
    Args:
        request: FastAPI request object
        
    Raises:
        HTTPException: 401 if API key is invalid or missing
    """
    if not API_SECRET_KEY:
        # Authentication disabled
        return

    api_key = request.headers.get("X-API-Key")
    if not api_key or api_key != API_SECRET_KEY:
        logger.warning(f"Unauthorized access attempt from {request.client}")
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key (X-API-Key header)",
        )


@app.on_event("startup")
async def startup_event() -> None:
    """
    Application startup event handler.
    
    Validates all critical configuration and logs startup status.
    Allows graceful degradation if optional services (like Telegram) are not configured.
    """
    logger.info("=" * 70)
    logger.info("🚀 AI Sprint Nutrition Planner Starting Up")
    logger.info("=" * 70)
    logger.info(f"Environment: {ENVIRONMENT}")
    logger.info("Version: 1.0.0")
    logger.info(f"Port: {PORT}")

    # Validate Gemini configuration (required)
    if not GEMINI_API_KEY:
        logger.error("❌ Gemini API key not configured")
        logger.error("   Set GEMINI_API_KEY environment variable")
    else:
        logger.info("✓ Gemini API configured")

    # Validate Firestore configuration (required for full app behavior, but do not crash)
    firestore_ready = False
    try:
        init_firestore()
        firestore_ready = True
        logger.info("✓ Firestore configured and initialized")

        initialized_user = initialize_user_data_architecture("tim")
        logger.info("✓ Persistent athlete memory initialized for user: %s", initialized_user)
    except Exception as e:
        logger.error(f"❌ Firestore initialization failed: {e}")
        logger.error("   Ensure the Cloud Run service account has Firestore access")

    # Check Telegram configuration (optional)
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("⚠ Telegram not configured - notifications disabled")
        logger.warning("  Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to enable")
    else:
        logger.info("✓ Telegram configured - notifications enabled")

    # Check API key configuration (optional)
    if API_SECRET_KEY:
        logger.info("✓ API key authentication enabled")
    else:
        logger.warning("⚠ API key authentication disabled (local development mode)")

    # Check automation authentication configuration (optional, does not fail startup)
    if AUTOMATION_SECRET:
        logger.info("Automation authentication enabled")
    else:
        logger.warning("Automation authentication disabled")

    logger.info(
        "Startup validation summary: Gemini=%s, Telegram=%s, Firestore=%s",
        "configured" if GEMINI_API_KEY else "missing",
        "configured" if (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID) else "missing",
        "configured" if firestore_ready else "missing",
    )

    logger.info("=" * 70)
    logger.info("✓ Startup validation complete - ready to serve requests")
    logger.info("=" * 70)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """
    Global exception handler for all unhandled exceptions.
    Logs full stack trace for debugging while returning safe error message.
    """
    logger.error(f"Unhandled exception: {type(exc).__name__}", exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Please check logs."},
    )


@app.get("/")
async def health_check() -> Dict[str, str]:
    """
    Health check endpoint.

    Returns:
        Dict: Status message.
    """
    logger.info("Health check requested")
    return {"status": "AI Sprint Nutrition Planner Running"}


@app.get("/health")
async def health_detailed() -> Dict[str, Any]:
    """
    Detailed health check endpoint.

    Returns:
        Dict: Service status and configuration info.
    """
    logger.info("Detailed health check requested")
    return {
        "status": "healthy",
        "service": "AI Sprint Nutrition Planner",
        "version": "1.0.0",
        "telegram_configured": bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID),
        "automation_configured": bool(AUTOMATION_SECRET),
    }


@app.post("/generate-week")
async def generate_week(request: Request) -> Dict[str, Any]:
    """
    Generate a weekly meal plan.

    Protected endpoint - requires X-API-Key header if API_SECRET_KEY is set.

    Process:
    1. Call Gemini to generate meal plan
    2. Save meal plan to Firestore
    3. Send shopping list via Telegram

    Args:
        request: FastAPI request object (for API key validation)

    Returns:
        Dict: Confirmation with plan date and message.

    Raises:
        HTTPException: 401 if API key invalid, 500 if generation fails.
    """
    try:
        # Validate API key if enabled
        _require_api_key(request)
        
        logger.info("Starting weekly meal plan generation...")

        # Step 1: Generate meal plan from Gemini
        logger.info("Step 1: Calling Gemini API...")
        meal_plan = generate_weekly_meal_plan()

        if not meal_plan:
            raise ValueError("Gemini returned empty meal plan")

        logger.info("✓ Meal plan generated successfully")

        # Step 2: Save to Firestore
        logger.info("Step 2: Saving meal plan to Firestore...")
        plan_date = save_weekly_plan(meal_plan)

        logger.info(f"✓ Meal plan saved for {plan_date}")

        # Step 3: Format and send shopping list via Telegram
        logger.info("Step 3: Sending shopping list via Telegram...")
        shopping_list = meal_plan.get("shopping_list", {})

        if shopping_list:
            shopping_message = _format_shopping_list(shopping_list, plan_date)
            if shopping_message.strip():
                try:
                    send_message(shopping_message)
                    logger.info("✓ Shopping list sent via Telegram")
                except ValueError as e:
                    if "not set" in str(e):
                        logger.warning(f"⚠ Telegram notification skipped: {e}")
                    else:
                        raise
            else:
                logger.warning("Shopping list validation produced no valid items; Telegram message not sent")
        else:
            logger.warning("No shopping list in meal plan")

        return {
            "status": "success",
            "message": f"Weekly meal plan generated and saved for {plan_date}",
            "plan_date": plan_date,
        }

    except ValueError as e:
        logger.error(f"Validation error: {e}")
        raise HTTPException(
            status_code=400,
            detail=f"Failed to generate meal plan: {str(e)}"
        )

    except Exception as e:
        logger.error(f"Unexpected error: {type(e).__name__}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Internal server error: {str(e)}"
        )


@app.post("/send-today")
async def send_today(request: Request) -> Dict[str, Any]:
    """
    Get today's meal plan and send via Telegram.

    Protected endpoint - requires X-API-Key header if API_SECRET_KEY is set.

    Process:
    1. Retrieve today's meal plan from Firestore
    2. Format today's meals
    3. Send Telegram message

    Args:
        request: FastAPI request object (for API key validation)

    Returns:
        Dict: Confirmation message.

    Raises:
        HTTPException: 401 if API key invalid, 404 if no plan found, 500 if send fails.
    """
    try:
        # Validate API key if enabled
        _require_api_key(request)
        
        logger.info("Starting today's meal plan send...")

        today = datetime.now().strftime("%Y-%m-%d")

        # Step 1: Get today's plan from Firestore
        logger.info(f"Step 1: Retrieving meal plan for {today}...")
        meal_plan = get_weekly_plan(today)

        if not meal_plan:
            logger.warning(f"No meal plan found for {today}")
            raise HTTPException(
                status_code=404,
                detail=f"No meal plan found for {today}"
            )

        logger.info("✓ Meal plan retrieved from Firestore")

        # Step 2: Format today's meals
        logger.info("Step 2: Formatting today's meals...")
        today_message = _format_today_meals(meal_plan, today)

        if not today_message:
            raise ValueError("Failed to format today's meals")

        logger.info("✓ Meals formatted")

        # Step 3: Send via Telegram
        logger.info("Step 3: Sending today's meals via Telegram...")
        try:
            send_message(today_message)
            logger.info("✓ Today's meals sent via Telegram")
        except ValueError as e:
            if "not set" in str(e):
                logger.warning(f"⚠ Telegram notification skipped: {e}")
            else:
                raise

        return {
            "status": "success",
            "message": f"Today's meal plan sent successfully",
            "date": today,
        }

    except HTTPException:
        raise

    except ValueError as e:
        logger.error(f"Validation error: {e}")
        raise HTTPException(
            status_code=400,
            detail=f"Failed to send today's meals: {str(e)}"
        )

    except Exception as e:
        logger.error(f"Unexpected error: {type(e).__name__}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Internal server error: {str(e)}"
        )


@app.post("/automation/generate-week")
async def automation_generate_week(request: Request) -> Dict[str, Any]:
    """
    Automation endpoint: generate next weekly meal plan with persistent memory.

    Does not modify existing user-facing endpoint behavior.
    """
    started_at = datetime.now(timezone.utc)
    success = False
    week_id = "n/a"

    if not validate_automation_request(request):
        duration_ms = int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000)
        logger.warning(
            "automation_type=generate-week timestamp=%s success=%s duration_ms=%s week_id=%s",
            started_at.isoformat(),
            success,
            duration_ms,
            week_id,
        )
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})

    try:
        result = run_generate_week_automation(user_id="tim")
        success = True
        week_id = str(result.get("week_id") or "n/a")
        return serialize_firestore_response(result)
    except Exception as e:
        logger.error("Automation generate-week failed: %s: %s", type(e).__name__, e)
        return serialize_firestore_response({
            "status": "failed",
            "error": str(e),
        })
    finally:
        duration_ms = int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000)
        logger.info(
            "automation_type=generate-week timestamp=%s success=%s duration_ms=%s week_id=%s",
            started_at.isoformat(),
            success,
            duration_ms,
            week_id,
        )


@app.post("/automation/send-today")
async def automation_send_today(request: Request) -> Dict[str, Any]:
    """
    Automation endpoint: send today's meal plan to Telegram.

    Uses athlete timezone and weekly plan memory storage.
    """
    started_at = datetime.now(timezone.utc)
    success = False
    week_id = "n/a"

    if not validate_automation_request(request):
        duration_ms = int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000)
        logger.warning(
            "automation_type=send-today timestamp=%s success=%s duration_ms=%s week_id=%s",
            started_at.isoformat(),
            success,
            duration_ms,
            week_id,
        )
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})

    try:
        result = run_send_today_automation(user_id="tim")
        success = True
        week_id = str(result.get("week_id") or "n/a")
        return serialize_firestore_response(result)
    except Exception as e:
        logger.error("Automation send-today failed: %s: %s", type(e).__name__, e)
        return serialize_firestore_response({
            "status": "failed",
            "error": str(e),
        })
    finally:
        duration_ms = int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000)
        logger.info(
            "automation_type=send-today timestamp=%s success=%s duration_ms=%s week_id=%s",
            started_at.isoformat(),
            success,
            duration_ms,
            week_id,
        )


@app.post("/automation/send-week-summary")
async def automation_send_week_summary(request: Request) -> Dict[str, Any]:
    """
    Automation endpoint: send weekly overview summary (Monday-oriented digest).
    """
    started_at = datetime.now(timezone.utc)
    success = False
    week_id = "n/a"

    if not validate_automation_request(request):
        duration_ms = int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000)
        logger.warning(
            "automation_type=send-week-summary timestamp=%s success=%s duration_ms=%s week_id=%s",
            started_at.isoformat(),
            success,
            duration_ms,
            week_id,
        )
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})

    try:
        result = run_send_week_summary_automation(user_id="tim")
        success = True
        week_id = str(result.get("week_id") or "n/a")
        return serialize_firestore_response(result)
    except Exception as e:
        logger.error("Automation send-week-summary failed: %s: %s", type(e).__name__, e)
        return serialize_firestore_response({
            "status": "failed",
            "error": str(e),
        })
    finally:
        duration_ms = int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000)
        logger.info(
            "automation_type=send-week-summary timestamp=%s success=%s duration_ms=%s week_id=%s",
            started_at.isoformat(),
            success,
            duration_ms,
            week_id,
        )


def _parse_quantity(quantity_str: str) -> tuple[float, str]:
    """
    Parse quantity string into numeric value and unit.
    
    Examples:
        "160g" → (160.0, "g")
        "2050ml" → (2050.0, "ml")
        "4 slices" → (4.0, "slices")
        "2 whole eggs" → (2.0, "whole eggs")
    
    Args:
        quantity_str: String like "160g", "2050ml", "4 slices", etc.
    
    Returns:
        Tuple of (numeric_value, unit_string). If no unit found, unit is empty string.
    """
    quantity_str = str(quantity_str).strip()
    if not quantity_str:
        return (0.0, "")
    
    # Try to extract number and unit from various formats
    # Pattern: number (with optional decimals) followed by optional unit
    match = re.match(r'^([-+]?\d*\.?\d+)\s*(.*)$', quantity_str)
    if match:
        try:
            numeric = float(match.group(1))
            unit = match.group(2).strip()
            return (numeric, unit)
        except (ValueError, AttributeError):
            pass
    
    return (0.0, quantity_str)


def _convert_unit_to_common(value: float, from_unit: str, to_unit: str) -> float:
    """
    Convert between compatible units (e.g., kg to g, ml to l).
    
    Args:
        value: Numeric value to convert.
        from_unit: Current unit (e.g., "kg", "ml").
        to_unit: Target unit (e.g., "g", "ml").
    
    Returns:
        Converted value. If units are incompatible, returns original value.
    """
    from_unit = from_unit.lower().strip()
    to_unit = to_unit.lower().strip()
    
    if from_unit == to_unit:
        return value
    
    # Weight conversions
    weight_conversions = {
        "kg": 1000,  # grams per kg
        "g": 1,
        "mg": 0.001,
    }
    
    # Volume conversions
    volume_conversions = {
        "l": 1000,  # ml per liter
        "ml": 1,
        "litre": 1000,
        "liter": 1000,
    }
    
    # Try weight conversion
    if from_unit in weight_conversions and to_unit in weight_conversions:
        from_grams = value * weight_conversions[from_unit]
        to_value = from_grams / weight_conversions[to_unit]
        return to_value
    
    # Try volume conversion
    if from_unit in volume_conversions and to_unit in volume_conversions:
        from_ml = value * volume_conversions[from_unit]
        to_value = from_ml / volume_conversions[to_unit]
        return to_value
    
    # Incompatible units, return original
    return value


def _aggregate_quantities(items: list[dict[str, str]]) -> dict[str, str]:
    """
    Aggregate quantities for duplicate ingredients, preserving units.
    
    Converts units to common base (g for weight, ml for volume) when summing.
    Preserves non-weight units like "slices", "rice cakes", "whole eggs".
    
    Args:
        items: List of {name, quantity} dicts.
    
    Returns:
        Dict mapping ingredient name to aggregated quantity string.
    """
    aggregated: dict[str, dict] = {}  # name -> {value, unit}
    
    for item in items:
        name = item["name"]
        quantity_str = item["quantity"]
        
        value, unit = _parse_quantity(quantity_str)
        
        if name not in aggregated:
            aggregated[name] = {"value": value, "unit": unit}
        else:
            existing = aggregated[name]
            
            # If units match or one is empty, just add values
            if unit == existing["unit"] or not unit or not existing["unit"]:
                existing["value"] += value
                if unit:
                    existing["unit"] = unit
            else:
                # Try to convert to common unit
                unit_lower = unit.lower()
                existing_unit_lower = existing["unit"].lower()
                
                # Check if both are weight or both are volume
                weight_units = {"kg", "g", "mg"}
                volume_units = {"l", "ml", "litre", "liter"}
                
                if (unit_lower in weight_units and existing_unit_lower in weight_units):
                    # Convert to grams (base weight unit)
                    converted_value = _convert_unit_to_common(value, unit, "g")
                    existing_value_in_g = _convert_unit_to_common(existing["value"], existing["unit"], "g")
                    existing["value"] = existing_value_in_g + converted_value
                    existing["unit"] = "g"
                elif (unit_lower in volume_units and existing_unit_lower in volume_units):
                    # Convert to ml (base volume unit)
                    converted_value = _convert_unit_to_common(value, unit, "ml")
                    existing_value_in_ml = _convert_unit_to_common(existing["value"], existing["unit"], "ml")
                    existing["value"] = existing_value_in_ml + converted_value
                    existing["unit"] = "ml"
                else:
                    # Incompatible units - keep both separate or just add the new one
                    # For now, keep the first unit and add values (graceful degradation)
                    existing["value"] += value
    
    # Convert back to string format
    result = {}
    for name, data in aggregated.items():
        value = data["value"]
        unit = data["unit"]
        
        # Format numeric value (remove unnecessary decimals)
        if value == int(value):
            value_str = str(int(value))
        else:
            value_str = f"{value:.1f}".rstrip('0').rstrip('.')
        
        if unit:
            # Add space if unit is not a single character (e.g., "g", "ml" don't need space)
            # but "slices", "rice cakes" do
            if len(unit) > 2:
                result[name] = f"{value_str} {unit}"
            else:
                result[name] = f"{value_str}{unit}"
        else:
            result[name] = value_str
    
    return result


def _format_shopping_list(shopping_list: Dict[str, Any], plan_date: str) -> str:
    """
    Format shopping list for Telegram message.

    Args:
        shopping_list (Dict): Shopping list data from meal plan.
        plan_date (str): Date of the meal plan.

    Returns:
        str: Formatted shopping list message for Telegram.
    """
    if not isinstance(shopping_list, dict):
        logger.error("Shopping list is not a dictionary")
        return ""

    category_config = {
        "protein": ("🥩", "Protein"),
        "carbohydrates": ("🍚", "Carbohydrates"),
        "vegetables": ("🥦", "Vegetables"),
        "fruit": ("🍌", "Fruit"),
        "dairy": ("🥛", "Dairy"),
        "fats": ("🥑", "Fats"),
        "other": ("📦", "Other"),
    }
    ordered_categories = [
        "protein",
        "carbohydrates",
        "vegetables",
        "fruit",
        "dairy",
        "fats",
        "other",
    ]

    normalized: dict[str, dict[str, str]] = {}  # category -> {name -> aggregated_quantity}

    for category, items in shopping_list.items():
        if not isinstance(items, list):
            logger.warning(f"Shopping list category '{category}' is not a list; skipping")
            continue

        valid_items: list[dict[str, str]] = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                logger.warning(f"Shopping list item at {category}[{idx}] is not an object; skipping")
                continue

            name = item.get("name")
            quantity = item.get("quantity")

            if name is None or str(name).strip() == "":
                logger.error(f"Shopping list item missing 'name' at {category}[{idx}]: {item}")
                continue
            if quantity is None or str(quantity).strip() == "":
                logger.error(f"Shopping list item missing 'quantity' at {category}[{idx}]: {item}")
                continue

            name_str = str(name).strip()
            quantity_str = str(quantity).strip()

            if name_str.lower() == "unknown" or quantity_str.lower() == "unknown":
                logger.error(f"Shopping list contains forbidden 'Unknown' value at {category}[{idx}]: {item}")
                continue

            valid_items.append({"name": name_str, "quantity": quantity_str})

        if valid_items:
            # Aggregate quantities for duplicate ingredients
            aggregated = _aggregate_quantities(valid_items)
            normalized[category] = aggregated
        else:
            logger.warning(f"Shopping list category '{category}' has no valid ingredients")

    if not normalized:
        logger.error("Shopping list has no valid ingredients after validation")
        return ""

    lines = [
        "<b>📋 Weekly Sprint Nutrition Shopping List</b>",
        "",
        "<b>Week of:</b>",
        f"{plan_date}",
        "",
    ]

    display_order = [cat for cat in ordered_categories if cat in normalized]
    extra_categories = [cat for cat in normalized.keys() if cat not in ordered_categories]
    display_order.extend(extra_categories)

    for category in display_order:
        emoji, label = category_config.get(category, ("📦", category.replace("_", " ").title()))
        lines.append(f"<b>{emoji} {label}</b>")
        lines.append("")

        for name, quantity in normalized[category].items():
            lines.append(f"• {name}: {quantity}")

        lines.append("")

    return "\n".join(lines).strip()


def _format_today_meals(meal_plan: Dict[str, Any], today: str) -> str:
    """
    Format today's meals for Telegram message.

    Handles the Gemini-generated meal plan structure where:
    - meals is a dict/object (not an array) with meal types as keys
    - daily_targets contains target macros with keys: calories, protein_g, carbohydrates_g, fat_g
    - day_name field contains the day name (Monday, Tuesday, etc)

    Args:
        meal_plan (Dict): Full meal plan data.
        today (str): Today's date (YYYY-MM-DD).

    Returns:
        str: Formatted meals message for Telegram.
    """
    def _pick(source: Dict[str, Any], keys: list[str], default: Any = "N/A") -> Any:
        for key in keys:
            value = source.get(key)
            if value is not None and value != "":
                return value
        return default

    def _to_number(value: Any) -> float | None:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)

        text = str(value).strip()
        if not text:
            return None

        match = re.search(r"-?\d+(?:\.\d+)?", text)
        if not match:
            return None

        try:
            return float(match.group())
        except ValueError:
            return None

    def _fmt_total(value: Any) -> str:
        number = _to_number(value)
        if number is None:
            return "N/A"
        if number.is_integer():
            return str(int(number))
        return f"{number:.1f}"

    # Extract nested plan payload if present.
    plan_payload = meal_plan.get("meal_plan", meal_plan)
    days = plan_payload.get("days", [])
    if not isinstance(days, list):
        logger.warning("_format_today_meals: 'days' is not a list")
        return ""

    today_day_name = datetime.strptime(today, "%Y-%m-%d").strftime("%A")

    today_data = None
    for day in days:
        if not isinstance(day, dict):
            continue
        day_name = day.get("day_name") or day.get("day") or day.get("weekday")
        day_date = day.get("date")
        if day_name == today_day_name or day_date == today:
            today_data = day
            break

    if not today_data:
        logger.warning(f"_format_today_meals: no day found for {today_day_name}/{today}")
        return ""

    detected_day = today_data.get("day_name") or today_data.get("day") or today_day_name
    logger.info(f"_format_today_meals: detected day={detected_day}")

    training_type = _pick(today_data, ["training_type", "training", "session_type"], "Recovery / Rest")
    targets = today_data.get("daily_targets", {})
    if not isinstance(targets, dict):
        targets = {}

    calories_target = _pick(targets, ["calories", "kcal", "calories_target"])
    protein_target = _pick(targets, ["protein_g", "protein", "protein_grams"])
    carbs_target = _pick(targets, ["carbohydrates_g", "carbs_g", "carbohydrates", "carbs", "carbohydrate_g"])
    fat_target = _pick(targets, ["fat_g", "fat", "fats"])

    logger.info(f"_format_today_meals: detected macro keys={list(targets.keys())}")

    message = "<b>🍽️ Today's Sprint Nutrition Plan</b>\n\n"
    message += f"<b>🏃 Training:</b>\n{training_type}\n\n"
    message += "<b>🎯 Daily Targets:</b>\n"
    message += f"{calories_target} kcal | {protein_target}g Protein | {carbs_target}g Carbs | {fat_target}g Fat\n\n"

    meals_payload = today_data.get("meals", {})
    meal_sections: list[tuple[str, Dict[str, Any]]] = []

    if isinstance(meals_payload, dict):
        meal_order = [
            "breakfast",
            "morning_tea",
            "pre_training_snack",
            "lunch",
            "post_training_recovery_shake",
            "dinner",
            "evening_snack",
        ]
        for key in meal_order:
            if key in meals_payload and isinstance(meals_payload[key], dict):
                meal_sections.append((key, meals_payload[key]))
        for key, value in meals_payload.items():
            if key not in meal_order and isinstance(value, dict):
                meal_sections.append((key, value))
    elif isinstance(meals_payload, list):
        for idx, value in enumerate(meals_payload, 1):
            if isinstance(value, dict):
                meal_sections.append((f"meal_{idx}", value))

    logger.info(f"_format_today_meals: detected meal keys={[k for k, _ in meal_sections]}")

    ingredient_name_keys = ["item", "name", "food", "ingredient", "description"]
    ingredient_qty_keys = ["quantity_g_ml", "quantity", "amount", "grams", "serving"]

    detected_ingredient_keys: set[str] = set()
    detected_meal_keys: set[str] = set()

    meal_emoji_by_key = {
        "breakfast": "🥣",
        "morning_tea": "🍎",
        "pre_training_snack": "⚡",
        "lunch": "🍗",
        "post_training_recovery_shake": "🥤",
        "dinner": "🍽️",
        "evening_snack": "🌙",
    }

    meal_label_by_key = {
        "breakfast": "Breakfast",
        "morning_tea": "Morning Tea",
        "lunch": "Lunch",
        "pre_training_snack": "Pre-Training Snack",
        "post_training_recovery_shake": "Post-Training Recovery Shake",
        "dinner": "Dinner",
        "evening_snack": "Evening Snack",
    }

    for meal_key, meal in meal_sections:
        detected_meal_keys.update(meal.keys())

        meal_name = _pick(meal, ["meal_name", "name", "title"], meal_key.replace("_", " ").title())
        meal_label = meal_label_by_key.get(meal_key, meal_key.replace("_", " ").title())
        emoji = meal_emoji_by_key.get(meal_key, "🍴")

        message += f"<b>{emoji} {meal_label}: {meal_name}</b>\n\n"
        message += "<b>The Plate:</b>\n"

        ingredients = meal.get("ingredients", [])
        if not isinstance(ingredients, list):
            ingredients = []

        for ingredient in ingredients:
            if isinstance(ingredient, dict):
                detected_ingredient_keys.update(ingredient.keys())
                ing_name = _pick(ingredient, ingredient_name_keys, "Unknown")
                ing_qty = _pick(ingredient, ingredient_qty_keys, "")
                if ing_qty:
                    message += f"• {ing_qty} {ing_name}\n"
                else:
                    message += f"• {ing_name}\n"
            else:
                message += f"• {ingredient}\n"

        calories = _pick(meal, ["calories", "kcal", "calories_target"])
        protein = _pick(meal, ["protein_g", "protein", "protein_grams"])
        carbs = _pick(meal, ["carbohydrates_g", "carbs_g", "carbohydrates", "carbs", "carbohydrate_g"])
        fat = _pick(meal, ["fat_g", "fat", "fats"])

        message += "\n<b>Macros:</b>\n"
        message += f"{calories} kcal | {protein}g Protein | {carbs}g Carbs | {fat}g Fat\n\n"

    # Daily totals: prefer daily_targets, otherwise calculate from meal macros.
    calc_calories = 0.0
    calc_protein = 0.0
    calc_carbs = 0.0
    calc_fat = 0.0

    for _, meal in meal_sections:
        meal_calories = _to_number(_pick(meal, ["calories", "kcal", "calories_target"], default=None))
        meal_protein = _to_number(_pick(meal, ["protein_g", "protein", "protein_grams"], default=None))
        meal_carbs = _to_number(_pick(meal, ["carbohydrates_g", "carbs_g", "carbohydrates", "carbs", "carbohydrate_g"], default=None))
        meal_fat = _to_number(_pick(meal, ["fat_g", "fat", "fats"], default=None))

        if meal_calories is not None:
            calc_calories += meal_calories
        if meal_protein is not None:
            calc_protein += meal_protein
        if meal_carbs is not None:
            calc_carbs += meal_carbs
        if meal_fat is not None:
            calc_fat += meal_fat

    logger.info(f"_format_today_meals: detected ingredient keys={sorted(detected_ingredient_keys)}")
    logger.info(f"_format_today_meals: detected meal keys={sorted(detected_meal_keys)}")

    daily_total_calories = _pick(targets, ["calories", "kcal", "calories_target"], default=None)
    daily_total_protein = _pick(targets, ["protein_g", "protein", "protein_grams"], default=None)
    daily_total_carbs = _pick(targets, ["carbohydrates_g", "carbs_g", "carbohydrates", "carbs", "carbohydrate_g"], default=None)
    daily_total_fat = _pick(targets, ["fat_g", "fat", "fats"], default=None)

    if daily_total_calories is None:
        daily_total_calories = calc_calories if calc_calories > 0 else None
    if daily_total_protein is None:
        daily_total_protein = calc_protein if calc_protein > 0 else None
    if daily_total_carbs is None:
        daily_total_carbs = calc_carbs if calc_carbs > 0 else None
    if daily_total_fat is None:
        daily_total_fat = calc_fat if calc_fat > 0 else None

    message += "<b>📊 Daily Summary:</b>\n\n"
    message += f"<b>Total Calories:</b>\n{_fmt_total(daily_total_calories)} kcal\n\n"
    message += f"<b>Total Protein:</b>\n{_fmt_total(daily_total_protein)}g\n\n"
    message += f"<b>Total Carbohydrates:</b>\n{_fmt_total(daily_total_carbs)}g\n\n"
    message += f"<b>Total Fat:</b>\n{_fmt_total(daily_total_fat)}g\n\n"

    training_text = str(training_type).lower()
    if any(token in training_text for token in ["maximum velocity", "plyometric", "sprint", "towing", "high intensity", "acceleration", "speed"]):
        performance_strategy = (
            "Prioritize glycogen availability before and after training to sustain CNS output, "
            "support fast twitch muscle performance, preserve explosive power, and accelerate recovery."
        )
    elif any(token in training_text for token in ["gym", "strength", "weights", "resistance", "lift"]):
        performance_strategy = (
            "Keep protein timing consistent to maximize protein synthesis, pair training with carbohydrate intake "
            "for glycogen restoration, and reinforce strength adaptation."
        )
    elif any(token in training_text for token in ["recovery", "rest", "prehab", "low intensity", "off"]):
        performance_strategy = (
            "Maintain high-quality protein intake, reduce carbohydrate intake appropriately to match lower output, "
            "and support long-term body composition goals."
        )
    else:
        performance_strategy = (
            "Align carbohydrate intake with session demand, maintain strong protein distribution across meals, "
            "and protect recovery quality for the next training block."
        )

    fueling_note = _pick(
        today_data,
        ["fueling_explanation", "fueling_strategy", "strategy", "coach_note", "notes", "explanation"],
        default="",
    )

    message += "<b>⚡ Fueling Strategy:</b>\n"
    if fueling_note:
        message += f"{fueling_note}\n\n"
    message += f"{performance_strategy}\n"

    return message.strip()
