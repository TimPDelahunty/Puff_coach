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
    display_name: str = "Tim"
    timezone: str = "Australia/Melbourne"
    active_nutrition_target_id: str = "current"
    active_preference_profile_id: str = "current"
    active_training_plan_id: str = "current"
    active_weekly_plan_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AthleteProfile(FirestoreModel):
    user_id: str
    sport: List[str] = Field(default_factory=lambda: ["100m", "200m sprint"])
    current_weight_kg: float = 80.0
    target_weight_min_kg: float = 75.0
    target_weight_max_kg: float = 76.0
    primary_goal: str = "Reduce body fat while maintaining or increasing lean muscle mass"
    secondary_goal: str = "Improve power-to-weight ratio without reducing sprint performance"
    current_challenge: str = "Reduce stubborn lower abdominal body fat while remaining strong and explosive"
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
            "monday": "Prehab",
            "tuesday": "Towing/Plyometrics + Maximum Velocity",
            "wednesday": "Long Endurance",
            "thursday": "Gym",
            "friday": "Gym + Acceleration",
            "saturday": "Short Endurance + Gym or Testing",
            "sunday": "Rest",
        }
    )
    periodization_phase: str = "body_recomposition"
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
