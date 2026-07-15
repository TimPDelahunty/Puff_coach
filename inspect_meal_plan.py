"""
Utility script to inspect the Gemini-generated meal plan from Firestore.
"""

import json
import logging
from firestore import get_weekly_plan

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def inspect_meal_plan():
    """Retrieve and display the meal plan structure."""
    try:
        # Get today's plan
        today_plan = get_weekly_plan("2026-07-14")
        
        if today_plan:
            print("\n" + "="*70)
            print("FIRESTORE MEAL PLAN STRUCTURE")
            print("="*70)
            print("\nFull document:")
            print(json.dumps(today_plan, indent=2, default=str))
            
            print("\n" + "="*70)
            print("MEAL PLAN (nested payload)")
            print("="*70)
            meal_plan = today_plan.get("meal_plan", {})
            print(json.dumps(meal_plan, indent=2, default=str))
            
            print("\n" + "="*70)
            print("DAYS ARRAY STRUCTURE")
            print("="*70)
            days = meal_plan.get("days", [])
            if days:
                print(f"Number of days: {len(days)}")
                if days:
                    print("\nFirst day structure:")
                    print(json.dumps(days[0], indent=2, default=str))
            else:
                print("No days array found")
        else:
            print("No meal plan found for 2026-07-14")
    except Exception as e:
        print(f"Error: {type(e).__name__}: {e}")

if __name__ == "__main__":
    inspect_meal_plan()
