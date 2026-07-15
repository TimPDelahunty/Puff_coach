"""
Test and validation script for Firestore JSON serialization.

Tests:
- DatetimeWithNanoseconds conversion to ISO 8601
- datetime conversion to ISO 8601
- Nested dict and list handling
- Response contract preservation (automation endpoint payloads)
"""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List
from unittest.mock import patch

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

from firestore_serializer import serialize_firestore_response


class FakeFirestoreDatetimeWithNanoseconds(datetime):
    def rfc3339(self) -> str:
        return "2026-07-15T00:49:59.312000Z"


def test_serialize_datetime():
    """Test standard datetime serialization."""
    logger.info("Testing standard datetime serialization...")
    
    dt = datetime(2026, 7, 15, 0, 49, 59, 312000)
    result = serialize_firestore_response(dt)
    
    assert isinstance(result, str), f"Expected str, got {type(result)}"
    assert "2026-07-15" in result, f"Date not found in {result}"
    assert "Z" in result or "+" in result, f"No timezone indicator in {result}"
    
    logger.info(f"✓ datetime serialized: {result}")


def test_serialize_firestore_datetime_with_nanoseconds():
    """Test Firestore-style datetime subclass serialization."""
    logger.info("Testing Firestore-style DatetimeWithNanoseconds serialization...")

    firestore_dt = FakeFirestoreDatetimeWithNanoseconds(
        2026,
        7,
        15,
        0,
        49,
        59,
        312000,
        tzinfo=timezone.utc,
    )
    result = serialize_firestore_response(firestore_dt)

    assert isinstance(result, str), f"Expected str, got {type(result)}"
    assert result == "2026-07-15T00:49:59.312000Z", f"Unexpected Firestore timestamp: {result}"

    nested = {
        "status": "success",
        "timestamp": firestore_dt,
    }
    nested_result = serialize_firestore_response(nested)
    json_payload = json.dumps(nested_result)

    assert '2026-07-15T00:49:59.312000Z' in json_payload, "Firestore timestamp not serialized in JSON payload"

    logger.info(f"✓ Firestore-style timestamp serialized: {result}")


def test_automation_generate_week_route_serializes_firestore_timestamp_payload():
    """Test automation route applies serializer to Firestore-style timestamps."""
    logger.info("Testing automation generate-week route serialization boundary...")

    import main
    from starlette.requests import Request

    firestore_dt = FakeFirestoreDatetimeWithNanoseconds(
        2026,
        7,
        15,
        0,
        49,
        59,
        312000,
        tzinfo=timezone.utc,
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/automation/generate-week",
        "headers": [],
    }
    request = Request(scope)

    with patch.object(main, "validate_automation_request", return_value=True), patch.object(
        main,
        "run_generate_week_automation",
        return_value={
            "status": "success",
            "week_id": "2026-07-14",
            "generated_at": firestore_dt,
        },
    ):
        result = asyncio.run(main.automation_generate_week(request))

    assert isinstance(result, dict), f"Expected dict, got {type(result)}"
    assert result["generated_at"] == "2026-07-15T00:49:59.312000Z"
    json_payload = json.dumps(result)
    assert '2026-07-15T00:49:59.312000Z' in json_payload

    logger.info("✓ automation generate-week route serializes Firestore-style timestamps")


def test_serialize_nested_dict():
    """Test recursive dict serialization."""
    logger.info("Testing nested dict serialization...")
    
    data = {
        "status": "success",
        "timestamp": datetime(2026, 7, 15, 0, 49, 59),
        "metadata": {
            "week_id": "2026-07-14",
            "generated_at": datetime(2026, 7, 15, 0, 49, 59),
            "counts": {
                "days": 7,
                "meals": 42,
            }
        },
        "items": [1, 2, 3]
    }
    
    result = serialize_firestore_response(data)
    
    # Verify dict structure is preserved
    assert isinstance(result, dict), "Result should be dict"
    assert result["status"] == "success", "Top-level string not preserved"
    assert isinstance(result["timestamp"], str), "Nested datetime not serialized"
    assert "2026-07-15" in result["timestamp"], f"Date missing from {result['timestamp']}"
    assert isinstance(result["metadata"]["generated_at"], str), "Deeply nested datetime not serialized"
    assert result["metadata"]["counts"]["days"] == 7, "Nested int not preserved"
    assert result["items"] == [1, 2, 3], "List not preserved"
    
    logger.info(f"✓ nested dict serialized successfully")


def test_serialize_list_with_dicts():
    """Test list of dicts serialization."""
    logger.info("Testing list of dicts serialization...")
    
    data = [
        {"id": 1, "created": datetime(2026, 7, 15, 0, 49, 59)},
        {"id": 2, "created": datetime(2026, 7, 15, 1, 0, 0)},
    ]
    
    result = serialize_firestore_response(data)
    
    assert isinstance(result, list), "Result should be list"
    assert len(result) == 2, "List length not preserved"
    assert result[0]["id"] == 1, "Dict in list not preserved"
    assert isinstance(result[0]["created"], str), "Datetime in dict in list not serialized"
    
    logger.info(f"✓ list of dicts serialized successfully")


def test_json_serializable():
    """Test that result is JSON-serializable."""
    logger.info("Testing JSON serializability...")
    
    data = {
        "status": "sent",
        "date": "2026-07-15",
        "week_id": "2026-07-14",
        "generated_at": datetime(2026, 7, 15, 0, 49, 59, 312000),
        "metadata": {
            "timezone": "UTC",
            "timestamp": datetime(2026, 7, 15, 1, 2, 3),
            "nested": {
                "created": datetime(2026, 7, 15, 2, 3, 4),
                "values": [1, 2, 3]
            }
        }
    }
    
    result = serialize_firestore_response(data)
    
    # This should not raise an exception
    json_str = json.dumps(result, indent=2)
    parsed = json.loads(json_str)
    
    assert parsed["status"] == "sent", "JSON parsing lost data"
    assert isinstance(parsed["generated_at"], str), "Timestamp not serialized in JSON"
    
    logger.info(f"✓ response is JSON serializable ({len(json_str)} bytes)")


def test_automation_response_contracts():
    """Test that automation response contracts are preserved."""
    logger.info("Testing automation response contracts...")
    
    # Test generate-week response
    generate_week_response = {
        "status": "success",
        "week_id": "2026-07-14",
        "generated_at": "2026-07-15 00:49:59 UTC",
    }
    
    result = serialize_firestore_response(generate_week_response)
    assert result["status"] == "success"
    assert result["week_id"] == "2026-07-14"
    assert isinstance(result["generated_at"], str)
    
    # Test send-today response
    send_today_response = {
        "status": "sent",
        "date": "2026-07-15",
        "week_id": "2026-07-14",
    }
    
    result = serialize_firestore_response(send_today_response)
    assert result["status"] == "sent"
    assert result["date"] == "2026-07-15"
    assert result["week_id"] == "2026-07-14"
    
    # Test send-week-summary response
    send_week_response = {
        "status": "sent",
        "week_id": "2026-07-14",
    }
    
    result = serialize_firestore_response(send_week_response)
    assert result["status"] == "sent"
    assert result["week_id"] == "2026-07-14"
    
    logger.info(f"✓ all automation response contracts preserved")


def test_none_and_primitives():
    """Test None and primitive type handling."""
    logger.info("Testing None and primitive types...")
    
    data = {
        "none_value": None,
        "str_value": "hello",
        "int_value": 42,
        "float_value": 3.14,
        "bool_value": True,
    }
    
    result = serialize_firestore_response(data)
    
    assert result["none_value"] is None
    assert result["str_value"] == "hello"
    assert result["int_value"] == 42
    assert result["float_value"] == 3.14
    assert result["bool_value"] is True
    
    logger.info(f"✓ None and primitives handled correctly")


def test_tuple_conversion():
    """Test that tuples are converted to lists for JSON."""
    logger.info("Testing tuple conversion...")
    
    data = {
        "items": (1, 2, 3),
        "nested": {"coords": (10, 20)}
    }
    
    result = serialize_firestore_response(data)
    
    assert isinstance(result["items"], list), "Tuple not converted to list"
    assert result["items"] == [1, 2, 3]
    assert isinstance(result["nested"]["coords"], list), "Nested tuple not converted"
    
    logger.info(f"✓ tuples converted to lists")


def test_build_user_prompt_with_firestore_timestamps():
    """
    Prove that _build_user_prompt() does not raise when the context dict
    contains Firestore-style DatetimeWithNanoseconds objects.

    This is the exact failure that was happening on Cloud Run:
      TypeError: Object of type DatetimeWithNanoseconds is not JSON serializable
    """
    logger.info("Testing _build_user_prompt() with Firestore-style timestamps in context...")

    from weekly_generation_service import _build_user_prompt

    firestore_dt = FakeFirestoreDatetimeWithNanoseconds(
        2026, 7, 15, 0, 49, 59, 312000, tzinfo=timezone.utc
    )

    # Simulate a context dict as built by _build_generation_context() when
    # Firestore documents contain timestamp fields.
    context_with_timestamps = {
        "user_id": "tim",
        "athlete_profile": {
            "name": "Tim",
            "created_at": firestore_dt,   # raw Firestore timestamp
            "updated_at": firestore_dt,
        },
        "nutrition_targets": {
            "calories": 2800,
            "last_updated": firestore_dt,  # raw Firestore timestamp
        },
        "preferences": {},
        "training_week": {},
        "previous_meals_eaten": [],
        "favourite_meals": [],
        "disliked_meals": [],
        "recently_used_ingredients": [],
    }

    # Must not raise TypeError
    prompt = _build_user_prompt(context_with_timestamps)

    assert isinstance(prompt, str), f"Expected str, got {type(prompt)}"
    assert "ATHLETE MEMORY CONTEXT" in prompt
    # The timestamp should appear as an ISO string, not crash
    assert "2026-07-15T00:49:59.312000Z" in prompt, \
        "Firestore timestamp was not serialized to ISO string in prompt"

    logger.info("✓ _build_user_prompt() handles DatetimeWithNanoseconds without error")


def _make_day(date_str: str, cal: float, pro: float, carb: float, fat: float) -> dict:
    """Build a valid day dict with a single meal containing the given macros."""
    meal = {
        "meal_name": "Test Meal",
        "ingredients": [],
        "calories": cal,
        "protein_g": pro,
        "carbohydrates_g": carb,
        "fat_g": fat,
    }
    return {
        "date": date_str,
        "day_name": "Monday",
        "training_type": "Sprint",
        "daily_targets": {"calories": cal, "protein_g": pro, "carbohydrates_g": carb, "fat_g": fat},
        "meals": {"breakfast": meal},
        "fueling_strategy": "Fuel well.",
    }


def _make_7_day_plan(per_day_cal=500.0, per_day_pro=40.0, per_day_carb=60.0, per_day_fat=20.0) -> dict:
    dates = [f"2026-07-{14 + i:02d}" for i in range(7)]
    return {
        "weekly_overview": {},
        "days": [_make_day(d, per_day_cal, per_day_pro, per_day_carb, per_day_fat) for d in dates],
        "shopping_list": {"protein": ["chicken"]},
    }


def test_python_computes_daily_totals_overriding_gemini_value():
    """
    Test 1: Gemini provides daily_totals calories=3392, meals sum to 3400.
    After validation, day['daily_totals']['calories'] must be 3400.0 (Python wins).
    """
    logger.info("Test 1: Python daily_totals overrides Gemini value...")

    from weekly_generation_service import _validate_generated_plan

    # Build a 7-day plan; day 0 has meals summing to 3400 but Gemini said 3392.
    plan = _make_7_day_plan(per_day_cal=3400.0, per_day_pro=180.0, per_day_carb=400.0, per_day_fat=90.0)
    # Simulate Gemini returning a wrong daily_totals
    plan["days"][0]["daily_totals"] = {"calories": 3392, "protein_g": 175, "carbohydrates_g": 398, "fat_g": 88}

    _validate_generated_plan(plan, ["breakfast"])

    computed = plan["days"][0]["daily_totals"]
    assert computed["calories"] == 3400.0, f"Expected 3400.0, got {computed['calories']}"
    assert computed["protein_g"] == 180.0
    assert computed["carbohydrates_g"] == 400.0
    assert computed["fat_g"] == 90.0

    logger.info("✓ Python daily_totals=3400 correctly overrides Gemini's 3392")


def test_python_computes_weekly_totals():
    """
    Test 2: Weekly totals must equal the Python sum of 7 days.
    Seven days × 500 kcal = 3500 total.
    """
    logger.info("Test 2: Python weekly totals equal sum of 7 days...")

    from weekly_generation_service import _validate_generated_plan, _compute_weekly_totals

    plan = _make_7_day_plan(per_day_cal=500.0, per_day_pro=40.0, per_day_carb=60.0, per_day_fat=20.0)
    _validate_generated_plan(plan, ["breakfast"])  # populates day["daily_totals"]
    weekly = _compute_weekly_totals(plan["days"])

    assert weekly["calories"] == 3500.0, f"Expected 3500.0, got {weekly['calories']}"
    assert weekly["protein_g"] == 280.0, f"Expected 280.0, got {weekly['protein_g']}"
    assert weekly["carbohydrates_g"] == 420.0
    assert weekly["fat_g"] == 140.0

    logger.info("✓ weekly_totals correctly computed as Python sum of 7 days")


def test_missing_meal_macro_fails_validation():
    """
    Test 3: A meal missing protein_g causes a validation error.
    """
    logger.info("Test 3: Missing meal macro causes validation failure...")

    from weekly_generation_service import _validate_generated_plan, WeeklyGenerationValidationError

    plan = _make_7_day_plan()
    # Remove protein_g from one meal
    del plan["days"][2]["meals"]["breakfast"]["protein_g"]

    try:
        _validate_generated_plan(plan, ["breakfast"])
        raise AssertionError("Should have FAILED but validation passed")
    except WeeklyGenerationValidationError as e:
        assert "protein_g missing or non-numeric" in str(e), f"Unexpected error: {e}"

    logger.info("✓ Missing protein_g correctly raises WeeklyGenerationValidationError")


def test_prompt_does_not_request_daily_or_weekly_totals():
    """
    Test 4: _build_user_prompt() must not ask Gemini for daily_totals or weekly_totals.
    """
    logger.info("Test 4: Prompt no longer requests daily_totals or weekly_totals...")

    from weekly_generation_service import _build_user_prompt

    context = {
        "user_id": "tim",
        "athlete_profile": {},
        "nutrition_targets": {},
        "preferences": {},
        "training_week": {},
        "previous_meals_eaten": [],
        "favourite_meals": [],
        "disliked_meals": [],
        "recently_used_ingredients": [],
    }

    prompt = _build_user_prompt(context)

    assert "daily_totals" not in prompt, "Prompt must not request daily_totals from Gemini"
    assert "weekly_totals" not in prompt, "Prompt must not request weekly_totals from Gemini"
    assert "do not calculate" in prompt.lower() or "omit" in prompt.lower(), \
        "Prompt must tell Gemini not to calculate totals"

    logger.info("✓ Prompt correctly omits daily_totals and weekly_totals requirements")


def run_all_tests():
    """Run all validation tests."""
    logger.info("=" * 60)
    logger.info("FIRESTORE SERIALIZER VALIDATION TESTS")
    logger.info("=" * 60)
    
    tests = [
        test_serialize_datetime,
        test_serialize_firestore_datetime_with_nanoseconds,
        test_build_user_prompt_with_firestore_timestamps,
        test_python_computes_daily_totals_overriding_gemini_value,
        test_python_computes_weekly_totals,
        test_missing_meal_macro_fails_validation,
        test_prompt_does_not_request_daily_or_weekly_totals,
        test_automation_generate_week_route_serializes_firestore_timestamp_payload,
        test_serialize_nested_dict,
        test_serialize_list_with_dicts,
        test_json_serializable,
        test_automation_response_contracts,
        test_none_and_primitives,
        test_tuple_conversion,
    ]
    
    failed = []
    for test_func in tests:
        try:
            test_func()
        except Exception as e:
            logger.error(f"✗ {test_func.__name__} FAILED: {e}")
            failed.append((test_func.__name__, str(e)))
    
    logger.info("=" * 60)
    if failed:
        logger.error(f"FAILED: {len(failed)}/{len(tests)} tests")
        for name, error in failed:
            logger.error(f"  - {name}: {error}")
        return False
    else:
        logger.info(f"SUCCESS: All {len(tests)} tests passed ✓")
        logger.info("=" * 60)
        return True


if __name__ == "__main__":
    success = run_all_tests()
    exit(0 if success else 1)
