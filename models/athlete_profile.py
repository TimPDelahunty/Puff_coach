"""
Pydantic model for the persistent athlete coaching profile.

Stored at:
    users/{userId}/coachingProfile/current

This document holds the permanent coaching context that drives every meal
plan generation request.  It is loaded once per generation and injected into
the Gemini context, removing the need to embed the full dietician.txt prompt
values inside the user-prompt string.

Fields are grouped into five sub-models that map directly to the Firestore
document structure:
    athlete          – identity and body-composition goals
    nutrition        – macro targets and carb-periodisation strategy
    training         – weekly schedule and session types
    preferences      – food likes, dislikes, allergies, meal structure
    coaching_rules   – sprint nutrition philosophy, recovery, weight loss
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class FirestoreModel(BaseModel):
    """Shared base: ignores unexpected fields, provides Firestore serialisation."""

    model_config = ConfigDict(extra="ignore")

    def to_firestore(self) -> Dict[str, Any]:
        """Return a dict suitable for Firestore .set() / .update() calls."""
        return self.model_dump(exclude_none=True)


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------

class AthleteInfo(FirestoreModel):
    """Physical identity and body-composition goals."""

    sport: List[str] = Field(
        default_factory=lambda: ["100m sprint", "200m sprint"],
        description="Events the athlete competes in.",
    )
    current_weight_kg: float = Field(80.0, description="Current body weight in kg.")
    target_weight_min_kg: float = Field(75.0, description="Lower bound of race weight target.")
    target_weight_max_kg: float = Field(76.0, description="Upper bound of race weight target.")
    primary_goal: str = Field(
        "Reduce body fat while maintaining or increasing lean muscle mass",
        description="Primary performance/composition objective.",
    )
    secondary_goal: str = Field(
        "Improve power-to-weight ratio without reducing sprint performance",
        description="Secondary objective.",
    )
    body_composition_goal: str = Field(
        "Gradual fat loss at 0.25-0.5 kg/week without compromising CNS output, "
        "explosive power, or recovery quality.",
        description="Body composition strategy detail.",
    )
    current_challenge: str = Field(
        "Reduce stubborn lower abdominal body fat while remaining strong and explosive.",
        description="Current training/body challenge.",
    )


class NutritionInfo(FirestoreModel):
    """Macro targets and carbohydrate periodisation rules."""

    calories_avg_kcal: int = Field(3100, description="Average daily calorie target.")
    calories_low_kcal: int = Field(2800, description="Calorie floor on rest/recovery days.")
    calories_high_kcal: int = Field(3400, description="Calorie ceiling on high-intensity days.")
    protein_g_min: int = Field(180, description="Minimum daily protein (g).")
    protein_g_max: int = Field(200, description="Maximum daily protein (g).")
    carbohydrates_g_min: int = Field(380, description="Minimum daily carbohydrates (g).")
    carbohydrates_g_max: int = Field(420, description="Maximum daily carbohydrates (g).")
    fat_g_min: int = Field(70, description="Minimum daily fat (g).")
    fat_g_max: int = Field(90, description="Maximum daily fat (g).")
    carbohydrate_strategy: str = Field(
        "High carbohydrate on sprint, plyometric, gym, and max-velocity days. "
        "Reduced carbohydrate on recovery and rest days. "
        "Protein remains constant at 180-200g every day.",
        description="Carb periodisation philosophy.",
    )
    high_carb_days: List[str] = Field(
        default_factory=lambda: [
            "max velocity",
            "sprint",
            "plyometrics",
            "gym",
            "testing",
            "acceleration",
        ],
        description="Session types that warrant higher carbohydrate intake.",
    )
    low_carb_days: List[str] = Field(
        default_factory=lambda: ["recovery", "rest", "prehab"],
        description="Session types that warrant lower carbohydrate intake.",
    )


class TrainingInfo(FirestoreModel):
    """Weekly training schedule and session type library."""

    weekly_schedule: Dict[str, str] = Field(
        default_factory=lambda: {
            "monday": "Prehab",
            "tuesday": "Towing/Plyometrics + Maximum Velocity",
            "wednesday": "Long Endurance",
            "thursday": "Gym",
            "friday": "Gym + Acceleration",
            "saturday": "Short Endurance + Gym or Testing",
            "sunday": "Rest",
        },
        description="Default weekly training structure (day -> session description).",
    )
    session_types: List[str] = Field(
        default_factory=lambda: [
            "Acceleration",
            "Maximum Velocity",
            "Towing/Resisted Sprinting",
            "Plyometrics",
            "Short Endurance",
            "Long Endurance",
            "Tempo",
            "Gym Strength",
            "Upper Body Aerobic",
            "Prehab",
            "Recovery",
            "Testing",
            "Rest",
        ],
        description="Full catalogue of session types the athlete performs.",
    )
    periodization_phase: str = Field(
        "body_recomposition",
        description="Current macrocycle phase (e.g. body_recomposition, competition_prep, off_season).",
    )


class PreferencesInfo(FirestoreModel):
    """Food preferences, allergies, exclusions, and meal-slot structure."""

    meal_structure: List[str] = Field(
        default_factory=lambda: [
            "breakfast",
            "morning_tea",
            "lunch",
            "pre_training_snack",
            "post_training_recovery_shake",
            "dinner",
        ],
        description="Ordered list of daily meal slots.",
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
        ],
        description="Foods the athlete enjoys and should appear regularly.",
    )
    disliked_foods: List[str] = Field(
        default_factory=list,
        description="Foods the athlete dislikes and should be avoided.",
    )
    allergies: List[str] = Field(
        default_factory=list,
        description="Confirmed food allergies — never include.",
    )
    exclusions: List[str] = Field(
        default_factory=list,
        description="Foods excluded for non-allergy reasons (intolerance, preference).",
    )
    breakfast_notes: str = Field(
        "Commonly oats, milk, cocoa nibs, fruit, protein powder, greek yoghurt, or eggs. "
        "Always include protein and complex carbs.",
        description="Guidance specific to the breakfast slot.",
    )
    morning_tea_notes: str = Field(
        "Typically greek yoghurt, protein powder, mixed nuts. "
        "Add fruit if higher carbs are needed.",
        description="Guidance specific to the morning tea slot.",
    )
    post_training_notes: str = Field(
        "Whey protein + dextrose powder shake. "
        "Optimise quantities for glycogen replacement and muscle recovery.",
        description="Guidance specific to the post-training recovery shake slot.",
    )
    pre_training_notes: str = Field(
        "Carbohydrate-rich, easy to digest, minimal fibre and fat. "
        "Avoid GI discomfort. Consumed 1-2 hours before training.",
        description="Guidance specific to the pre-training snack slot.",
    )


class CoachingRules(FirestoreModel):
    """Sprint nutrition philosophy, recovery principles, and weight-loss strategy."""

    sprint_nutrition_philosophy: str = Field(
        "Carbohydrate availability drives sprint performance. "
        "Prioritise carb intake on training days. "
        "Never compromise pre-session fuelling or post-session recovery. "
        "Distribute protein evenly across all six meals (25-40g per meal). "
        "Include omega-3 sources at least twice per week for anti-inflammatory recovery.",
        description="Core sprint nutrition philosophy applied to every plan.",
    )
    recovery_principles: str = Field(
        "Post-training: fast-digesting protein (whey) + rapid carbs (dextrose) within 30 minutes. "
        "Sleep quality, hydration, and glycogen restoration are primary recovery drivers. "
        "Rotate protein sources (chicken, fish, beef, eggs, dairy) to ensure amino acid variety. "
        "Include vegetables at lunch and dinner for micronutrient density.",
        description="Recovery nutrition principles.",
    )
    weight_loss_strategy: str = Field(
        "Target 0.25-0.5kg per week through a small sustainable calorie deficit. "
        "Adjust non-training day carbohydrates first before reducing overall calories. "
        "Never reduce pre-training carbs, post-training recovery nutrition, or protein intake. "
        "Monitor weekly average weight, sprint performance, gym performance, and recovery quality. "
        "If weight loss stalls, reduce rest-day carbohydrates before touching training-day targets.",
        description="Body recomposition and weight management strategy.",
    )
    fueling_reminder_template: str = Field(
        "Link every day's fueling strategy to the training demand: "
        "glycogen availability, CNS output, fast-twitch muscle performance, "
        "recovery, muscle repair, and hydration.",
        description="Template reminder for fueling_strategy field generation.",
    )
    supplement_notes: str = Field(
        "Whey protein isolate post-training. "
        "Dextrose powder post-training for glycogen replenishment. "
        "Consider creatine monohydrate during strength phases. "
        "Vitamin D and omega-3 fish oil as general health support.",
        description="Evidence-based supplement recommendations.",
    )


# ---------------------------------------------------------------------------
# Root coaching profile document
# ---------------------------------------------------------------------------

class AthleteCoachingProfile(FirestoreModel):
    """
    Complete persistent coaching profile for one athlete.

    Stored at:  users/{userId}/coachingProfile/current

    All sub-models carry sensible defaults so the document can be bootstrapped
    with a single create_profile() call without any arguments.
    """

    profile_id: str = Field("current", description="Document ID within coachingProfile collection.")
    user_id: str = Field(..., description="Parent user document ID.")
    display_name: str = Field("Tim", description="Athlete display name.")
    timezone: str = Field("Australia/Melbourne", description="Athlete local timezone.")

    athlete: AthleteInfo = Field(default_factory=AthleteInfo)
    nutrition: NutritionInfo = Field(default_factory=NutritionInfo)
    training: TrainingInfo = Field(default_factory=TrainingInfo)
    preferences: PreferencesInfo = Field(default_factory=PreferencesInfo)
    coaching_rules: CoachingRules = Field(default_factory=CoachingRules)

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def to_firestore(self) -> Dict[str, Any]:
        """
        Serialise for Firestore storage.

        Sub-models are serialised to nested dicts.
        None values are excluded to keep the document lean.
        """
        data = self.model_dump(exclude_none=True)
        # Ensure sub-models are plain dicts (model_dump already does this,
        # but this makes the intent explicit for future maintainers).
        for field in ("athlete", "nutrition", "training", "preferences", "coaching_rules"):
            if field in data and not isinstance(data[field], dict):
                data[field] = getattr(self, field).to_firestore()
        return data
