"""
Pydantic models for persistent athlete coaching memory in Firestore.

Collections scaffolded under:
users/{userId}
  - profile
  - nutritionTargets
  - preferences
  - trainingPlans
  - weeklyPlans
  - mealHistory
  - generationHistory
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class FirestoreModel(BaseModel):
    """Base model with Firestore-friendly serialization."""

    model_config = ConfigDict(extra="ignore")

    def to_firestore(self) -> Dict[str, Any]:
        return self.model_dump(exclude_none=True)


class UserRoot(FirestoreModel):
    user_id: str
    display_name: str = "Puff"
    timezone: str = "Australia/Melbourne"
    active_nutrition_target_id: str = "current"
    active_preference_profile_id: str = "current"
    active_training_plan_id: str = "current"
    active_weekly_plan_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AthleteProfile(FirestoreModel):
    user_id: str
    timezone: str = "Australia/Melbourne"
    athlete: Dict[str, Any] = Field(
        default_factory=lambda: {
            "name": "Puff",
            "sport": "triathlon",
            "race_name": "",
            "race_date": "",
            "race_distance": "sprint",
            "current_level": "beginner",
            "goals": ["finish"],
            "weekly_training_days": 6,
            "available_training_time": "",
            "swim_background": "",
            "bike_background": "",
            "run_background": "",
            "injuries": "",
            "strength_training": True,
        }
    )
    updated_at: Optional[datetime] = None


class NutritionTargets(FirestoreModel):
    profile_id: str = "current"
    calories_avg_kcal: int = 3100
    calories_low_kcal: int = 2800
    calories_high_kcal: int = 3400
    protein_g_min: int = 180
    protein_g_max: int = 200
    carbohydrates_g_min: int = 380
    carbohydrates_g_max: int = 420
    fat_g_min: int = 70
    fat_g_max: int = 90
    updated_at: Optional[datetime] = None


class Preferences(FirestoreModel):
    profile_id: str = "current"
    preferred_daily_structure: List[str] = Field(
        default_factory=lambda: [
            "breakfast",
            "morning_tea",
            "lunch",
            "pre_training_snack",
            "post_training_recovery_shake",
            "dinner",
        ]
    )
    preferred_foods: List[str] = Field(
        default_factory=lambda: [
            "oats",
            "milk",
            "cocoa nibs",
            "rice",
            "eggs",
            "greek yoghurt",
            "protein powder",
            "mixed nuts",
            "lean beef",
            "chicken",
            "fish",
            "fruit",
            "vegetables",
        ]
    )
    allergies: List[str] = Field(default_factory=list)
    exclusions: List[str] = Field(default_factory=list)
    updated_at: Optional[datetime] = None


class TrainingPlan(FirestoreModel):
    plan_id: str = "current"
    weekly_structure: Dict[str, str] = Field(
        default_factory=lambda: {
            "monday": "Swim technique + easy run",
            "tuesday": "Bike intervals",
            "wednesday": "Run tempo",
            "thursday": "Swim endurance + strength",
            "friday": "Bike endurance",
            "saturday": "Long bike + brick run",
            "sunday": "Recovery / rest",
        }
    )
    periodization_phase: str = "base_build"
    updated_at: Optional[datetime] = None


class WeeklyPlan(FirestoreModel):
    week_id: str
    week_start_date: str
    week_end_date: str
    status: Literal["draft", "active", "archived"] = "draft"
    generated_at: Optional[datetime] = None
    generation_id: Optional[str] = None
    updated_at: Optional[datetime] = None


class MealHistoryEntry(FirestoreModel):
    entry_id: str
    date: str
    week_id: Optional[str] = None
    training_type: Optional[str] = None
    daily_totals: Dict[str, float] = Field(default_factory=dict)
    meals: Dict[str, Any] = Field(default_factory=dict)
    source: Literal["plan", "manual", "migration"] = "plan"
    recorded_at: Optional[datetime] = None


class GenerationHistoryEntry(FirestoreModel):
    generation_id: str
    generated_at: Optional[datetime] = None
    model: Optional[str] = None
    prompt_version: Optional[str] = None
    generation_type: Literal["weekly_plan", "daily_regenerate", "meal_swap", "bootstrap"] = "weekly_plan"
    status: Literal["success", "failed", "partial"] = "success"
    input_context: Dict[str, Any] = Field(default_factory=dict)
    output_refs: Dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = None
