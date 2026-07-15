"""
Debug script to test the formatter directly.
"""

import json
from datetime import datetime
from firestore import get_weekly_plan
from main import _format_today_meals

# Get the meal plan
today_plan = get_weekly_plan("2026-07-14")

if today_plan:
    print("\n" + "="*70)
    print("DEBUGGING MEAL FORMATTER")
    print("="*70)
    
    print("\nTop-level keys in returned document:")
    print(list(today_plan.keys()))
    
    # Check if there's a meal_plan key
    if "meal_plan" in today_plan:
        print("\n✓ Found 'meal_plan' key in document")
        plan_payload = today_plan.get("meal_plan", {})
    elif "days" in today_plan:
        print("\n✓ Found 'days' key at top level (legacy format)")
        plan_payload = today_plan
    else:
        print("\n✗ No meal_plan or days found")
        plan_payload = today_plan
    
    today_date = "2026-07-14"
    today_date_obj = datetime.strptime(today_date, "%Y-%m-%d")
    today_day_name = today_date_obj.strftime("%A")
    
    print(f"\nToday's date: {today_date}")
    print(f"Today's day name: {today_day_name}")
    
    # Get the plan payload
    days = plan_payload.get("days", [])
    
    print(f"\nDays in meal plan: {len(days)}")
    print("\nFirst 3 days structure:")
    for i, day in enumerate(days[:3]):
        print(f"\n  Day {i}:")
        print(f"    Keys: {list(day.keys()) if isinstance(day, dict) else 'not a dict'}")
        if isinstance(day, dict):
            print(f"    'day' field: {day.get('day')}")
            print(f"    'date' field: {day.get('date')}")
    
    # Try to find today
    print(f"\n\nLooking for day: {today_day_name}")
    
    today_entry = None
    for idx, day in enumerate(days):
        if not isinstance(day, dict):
            continue
        day_name = day.get("day")
        if day_name == today_day_name:
            print(f"✓ Found matching day at index {idx}: {day_name}")
            today_entry = day
            break
    
    if not today_entry:
        print(f"✗ No matching day found")
        print(f"\nAll day field values:")
        for day in days:
            if isinstance(day, dict):
                print(f"  {day.get('day')}")
    else:
        print(f"\nToday's entry keys: {list(today_entry.keys())}")
        print(f"Meals type: {type(today_entry.get('meals'))}")
        
        meals = today_entry.get("meals", {})
        if isinstance(meals, dict):
            print(f"Meal types: {list(meals.keys())}")
        else:
            print(f"Meals is not a dict: {type(meals)}")
    
    # Test the formatter
    print("\n" + "="*70)
    print("TESTING FORMATTER")
    print("="*70)
    
    result = _format_today_meals(plan_payload, today_date)
    
    if result:
        print("\n✓ Formatter returned content")
        print("\nFormatted output (first 500 chars):")
        print(result[:500])
    else:
        print("\n✗ Formatter returned empty string")
else:
    print("No meal plan found")
