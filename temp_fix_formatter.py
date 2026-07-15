# This shows the mapping

OLD:
day field: day.get("day") 
nutritional_targets with keys: calories_target, protein_target_g, etc.

ACTUAL GEMINI OUTPUT:
day_name field: day.get("day_name")
daily_targets dict with keys that need extraction

Let me check day 0 structure properly:
from firestore import get_weekly_plan
plan = get_weekly_plan("2026-07-14")
import json
print(json.dumps(plan["meal_plan"]["days"][0], indent=2)[:1000])
