"""
Tests for profile_service.py and models/athlete_profile.py.

Tests are fully unit-tested using mocks — no live Firestore connection required.

Run:
    python3 test_profile_service.py
"""

from __future__ import annotations

import json
import logging
import sys
import unittest
from datetime import datetime, timezone
from typing import Any, Dict
from unittest.mock import MagicMock, patch, call

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Build a minimal Firestore mock so importing profile_service doesn't require
# the real Firebase SDK to be installed in the test runner environment.
# We mock at the module level BEFORE importing our own code.
# ---------------------------------------------------------------------------

def _build_firestore_mock():
    """Return a MagicMock that behaves like firebase_admin.firestore."""
    mock = MagicMock()
    mock.SERVER_TIMESTAMP = "SERVER_TIMESTAMP_SENTINEL"
    return mock


_firestore_mock = _build_firestore_mock()

# Patch firebase_admin before any local imports touch it.
sys.modules.setdefault("firebase_admin", MagicMock())
sys.modules["firebase_admin"].firestore = _firestore_mock
sys.modules.setdefault("firebase_admin.firestore", _firestore_mock)

# Patch other cloud deps the import chain may hit.
for _m in [
    "google.cloud.exceptions",
    "google.cloud.firestore",
    "google.genai",
    "google.genai.types",
    "dotenv",
]:
    if _m not in sys.modules:
        sys.modules[_m] = MagicMock()

# google.cloud.firestore_v1._helpers must NOT be a MagicMock so that
# firestore_serializer.py's try/except import fails cleanly and
# _FIRESTORE_DATETIME_TYPES stays as a tuple of real types only.
sys.modules.pop("google.cloud.firestore_v1", None)
sys.modules.pop("google.cloud.firestore_v1._helpers", None)
sys.modules.pop("google.api_core", None)
sys.modules.pop("google.api_core.datetime_helpers", None)

# Now safe to import local modules.
from models.athlete_profile import (  # noqa: E402
    AthleteCoachingProfile,
    AthleteInfo,
    CoachingRules,
    NutritionInfo,
    PreferencesInfo,
    TrainingInfo,
)
import profile_service  # noqa: E402
from profile_service import (  # noqa: E402
    _deep_merge,
    _flatten_for_firestore,
    create_profile,
    get_or_create_profile,
    get_profile,
    update_profile,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_mock_doc(exists: bool = True, data: Dict[str, Any] = None) -> MagicMock:
    """Return a mock Firestore DocumentSnapshot."""
    doc = MagicMock()
    doc.exists = exists
    doc.to_dict.return_value = data or {}
    return doc


def _make_mock_ref(doc: MagicMock) -> MagicMock:
    """Return a mock DocumentReference backed by the given doc snapshot."""
    ref = MagicMock()
    ref.get.return_value = doc
    return ref


# ---------------------------------------------------------------------------
# Model tests
# ---------------------------------------------------------------------------

class TestAthleteCoachingProfileModel(unittest.TestCase):

    def test_default_instantiation(self):
        """Profile can be created with only user_id."""
        profile = AthleteCoachingProfile(user_id="tim")
        self.assertEqual(profile.user_id, "tim")
        self.assertEqual(profile.profile_id, "current")
        self.assertIsInstance(profile.athlete, AthleteInfo)
        self.assertIsInstance(profile.nutrition, NutritionInfo)
        self.assertIsInstance(profile.training, TrainingInfo)
        self.assertIsInstance(profile.preferences, PreferencesInfo)
        self.assertIsInstance(profile.coaching_rules, CoachingRules)
        logger.info("✓ AthleteCoachingProfile default instantiation")

    def test_default_athlete_values(self):
        """Default athlete values match the dietician.txt baseline."""
        a = AthleteInfo()
        self.assertAlmostEqual(a.current_weight_kg, 80.0)
        self.assertAlmostEqual(a.target_weight_min_kg, 75.0)
        self.assertAlmostEqual(a.target_weight_max_kg, 76.0)
        self.assertIn("100m sprint", a.sport)
        logger.info("✓ AthleteInfo defaults correct")

    def test_default_nutrition_values(self):
        """Default nutrition targets match the dietician.txt baseline."""
        n = NutritionInfo()
        self.assertEqual(n.calories_avg_kcal, 3100)
        self.assertEqual(n.calories_low_kcal, 2800)
        self.assertEqual(n.calories_high_kcal, 3400)
        self.assertEqual(n.protein_g_min, 180)
        self.assertEqual(n.protein_g_max, 200)
        self.assertEqual(n.carbohydrates_g_min, 380)
        self.assertEqual(n.carbohydrates_g_max, 420)
        self.assertEqual(n.fat_g_min, 70)
        self.assertEqual(n.fat_g_max, 90)
        self.assertIn("sprint", n.high_carb_days)
        self.assertIn("rest", n.low_carb_days)
        logger.info("✓ NutritionInfo defaults correct")

    def test_default_training_schedule(self):
        """Default weekly schedule matches the dietician.txt baseline."""
        t = TrainingInfo()
        self.assertIn("monday", t.weekly_schedule)
        self.assertIn("sunday", t.weekly_schedule)
        self.assertEqual(t.weekly_schedule["sunday"], "Rest")
        self.assertIn("tuesday", t.weekly_schedule)
        logger.info("✓ TrainingInfo defaults correct")

    def test_default_preferences(self):
        """Default preferred foods and meal structure are populated."""
        p = PreferencesInfo()
        self.assertIn("oats", p.preferred_foods)
        self.assertIn("chicken", p.preferred_foods)
        self.assertIn("breakfast", p.meal_structure)
        self.assertIn("post_training_recovery_shake", p.meal_structure)
        self.assertEqual(len(p.meal_structure), 6)
        logger.info("✓ PreferencesInfo defaults correct")

    def test_default_coaching_rules(self):
        """Coaching rules contain key sprint nutrition phrases."""
        c = CoachingRules()
        self.assertIn("carbohydrate", c.sprint_nutrition_philosophy.lower())
        self.assertIn("protein", c.recovery_principles.lower())
        self.assertIn("0.25", c.weight_loss_strategy)
        logger.info("✓ CoachingRules defaults correct")

    def test_to_firestore_excludes_none(self):
        """to_firestore() must not include None values."""
        profile = AthleteCoachingProfile(user_id="tim")
        doc = profile.to_firestore()
        self.assertNotIn("created_at", doc)
        self.assertNotIn("updated_at", doc)
        self.assertIsInstance(doc["athlete"], dict)
        self.assertIsInstance(doc["nutrition"], dict)
        logger.info("✓ to_firestore() excludes None and serialises sub-models")

    def test_to_firestore_nested_structure(self):
        """to_firestore() produces the expected nested dict shape."""
        profile = AthleteCoachingProfile(user_id="tim")
        doc = profile.to_firestore()
        self.assertIn("athlete", doc)
        self.assertIn("current_weight_kg", doc["athlete"])
        self.assertIn("nutrition", doc)
        self.assertIn("calories_avg_kcal", doc["nutrition"])
        self.assertIn("training", doc)
        self.assertIn("weekly_schedule", doc["training"])
        self.assertIn("preferences", doc)
        self.assertIn("meal_structure", doc["preferences"])
        self.assertIn("coaching_rules", doc)
        logger.info("✓ to_firestore() nested structure is correct")

    def test_model_validate_round_trip(self):
        """A profile serialised to dict and re-parsed must be equivalent."""
        original = AthleteCoachingProfile(user_id="tim")
        data = original.to_firestore()
        data["user_id"] = "tim"
        restored = AthleteCoachingProfile.model_validate(data)
        self.assertEqual(restored.user_id, original.user_id)
        self.assertAlmostEqual(
            restored.athlete.current_weight_kg,
            original.athlete.current_weight_kg,
        )
        self.assertEqual(
            restored.nutrition.calories_avg_kcal,
            original.nutrition.calories_avg_kcal,
        )
        logger.info("✓ model_validate round-trip preserves all values")

    def test_custom_overrides_applied(self):
        """Field overrides are respected when provided directly."""
        profile = AthleteCoachingProfile(
            user_id="tim",
            athlete=AthleteInfo(current_weight_kg=79.0),
            nutrition=NutritionInfo(calories_avg_kcal=3000),
        )
        self.assertAlmostEqual(profile.athlete.current_weight_kg, 79.0)
        self.assertEqual(profile.nutrition.calories_avg_kcal, 3000)
        logger.info("✓ Custom field overrides are respected")

    def test_json_serializable(self):
        """to_firestore() output must be JSON-serialisable (no datetime objects)."""
        profile = AthleteCoachingProfile(user_id="tim")
        doc = profile.to_firestore()
        # Should not raise
        serialised = json.dumps(doc)
        parsed = json.loads(serialised)
        self.assertEqual(parsed["user_id"], "tim")
        logger.info("✓ to_firestore() output is JSON-serialisable")


# ---------------------------------------------------------------------------
# Helper function tests
# ---------------------------------------------------------------------------

class TestHelpers(unittest.TestCase):

    def test_deep_merge_flat(self):
        base = {"a": 1, "b": 2}
        override = {"b": 99, "c": 3}
        result = _deep_merge(base, override)
        self.assertEqual(result, {"a": 1, "b": 99, "c": 3})
        logger.info("✓ _deep_merge flat dict")

    def test_deep_merge_nested(self):
        base = {"athlete": {"weight": 80, "sport": "sprint"}}
        override = {"athlete": {"weight": 79}}
        result = _deep_merge(base, override)
        self.assertEqual(result["athlete"]["weight"], 79)
        self.assertEqual(result["athlete"]["sport"], "sprint")  # preserved
        logger.info("✓ _deep_merge nested dict merges without clobbering sibling keys")

    def test_deep_merge_does_not_mutate_base(self):
        base = {"a": {"x": 1}}
        override = {"a": {"y": 2}}
        _deep_merge(base, override)
        self.assertNotIn("y", base["a"])
        logger.info("✓ _deep_merge does not mutate base dict")

    def test_flatten_for_firestore_flat(self):
        data = {"status": "active", "timezone": "UTC"}
        result = _flatten_for_firestore(data)
        self.assertEqual(result, {"status": "active", "timezone": "UTC"})
        logger.info("✓ _flatten_for_firestore flat dict unchanged")

    def test_flatten_for_firestore_nested(self):
        data = {"athlete": {"current_weight_kg": 79.0, "sport": ["100m"]}}
        result = _flatten_for_firestore(data)
        self.assertIn("athlete.current_weight_kg", result)
        self.assertEqual(result["athlete.current_weight_kg"], 79.0)
        # Lists should not be further flattened
        self.assertIn("athlete.sport", result)
        self.assertEqual(result["athlete.sport"], ["100m"])
        logger.info("✓ _flatten_for_firestore nested dict uses dot notation")

    def test_flatten_for_firestore_deeply_nested(self):
        data = {"a": {"b": {"c": 42}}}
        result = _flatten_for_firestore(data)
        self.assertIn("a.b.c", result)
        self.assertEqual(result["a.b.c"], 42)
        logger.info("✓ _flatten_for_firestore deeply nested dict")


# ---------------------------------------------------------------------------
# Service function tests (Firestore mocked)
# ---------------------------------------------------------------------------

class TestCreateProfile(unittest.TestCase):

    def _patch_ref(self, mock_ref):
        """Patch _profile_ref to return mock_ref."""
        return patch.object(profile_service, "_profile_ref", return_value=mock_ref)

    def test_create_profile_writes_to_firestore(self):
        """create_profile() calls .set() on the correct document reference."""
        mock_ref = MagicMock()
        with self._patch_ref(mock_ref), patch.object(profile_service, "init_firestore"):
            result = create_profile("tim")

        mock_ref.set.assert_called_once()
        written = mock_ref.set.call_args[0][0]
        self.assertEqual(written["user_id"], "tim")
        self.assertIn("athlete", written)
        self.assertIn("nutrition", written)
        self.assertIn("training", written)
        self.assertIn("preferences", written)
        self.assertIn("coaching_rules", written)
        self.assertEqual(written["created_at"], "SERVER_TIMESTAMP_SENTINEL")
        logger.info("✓ create_profile() writes correct document structure")

    def test_create_profile_returns_model(self):
        """create_profile() returns an AthleteCoachingProfile instance."""
        mock_ref = MagicMock()
        with self._patch_ref(mock_ref), patch.object(profile_service, "init_firestore"):
            result = create_profile("tim")

        self.assertIsInstance(result, AthleteCoachingProfile)
        self.assertEqual(result.user_id, "tim")
        logger.info("✓ create_profile() returns AthleteCoachingProfile")

    def test_create_profile_applies_overrides(self):
        """create_profile() respects overrides for sub-model fields."""
        mock_ref = MagicMock()
        overrides = {"athlete": {"current_weight_kg": 78.5}}
        with self._patch_ref(mock_ref), patch.object(profile_service, "init_firestore"):
            result = create_profile("tim", overrides=overrides)

        self.assertAlmostEqual(result.athlete.current_weight_kg, 78.5)
        written = mock_ref.set.call_args[0][0]
        self.assertAlmostEqual(written["athlete"]["current_weight_kg"], 78.5)
        logger.info("✓ create_profile() applies overrides correctly")

    def test_create_profile_raises_on_empty_user_id(self):
        """create_profile() raises ValueError for empty user_id."""
        with self.assertRaises(ValueError):
            create_profile("")
        with self.assertRaises(ValueError):
            create_profile("   ")
        logger.info("✓ create_profile() raises ValueError for empty user_id")


class TestGetProfile(unittest.TestCase):

    def _patch_ref(self, mock_ref):
        return patch.object(profile_service, "_profile_ref", return_value=mock_ref)

    def test_get_profile_returns_model_when_exists(self):
        """get_profile() returns an AthleteCoachingProfile when document exists."""
        stored_data = {
            "user_id": "tim",
            "profile_id": "current",
            "display_name": "Tim",
            "timezone": "Australia/Melbourne",
            "athlete": {"current_weight_kg": 79.5, "sport": ["100m sprint"]},
            "nutrition": {"calories_avg_kcal": 3050},
            "training": {},
            "preferences": {},
            "coaching_rules": {},
        }
        mock_doc = _make_mock_doc(exists=True, data=stored_data)
        mock_ref = _make_mock_ref(mock_doc)

        with self._patch_ref(mock_ref), patch.object(profile_service, "init_firestore"):
            result = get_profile("tim")

        self.assertIsInstance(result, AthleteCoachingProfile)
        self.assertAlmostEqual(result.athlete.current_weight_kg, 79.5)
        self.assertEqual(result.nutrition.calories_avg_kcal, 3050)
        logger.info("✓ get_profile() returns correct AthleteCoachingProfile from Firestore")

    def test_get_profile_returns_none_when_missing(self):
        """get_profile() returns None when document does not exist."""
        mock_doc = _make_mock_doc(exists=False)
        mock_ref = _make_mock_ref(mock_doc)

        with self._patch_ref(mock_ref), patch.object(profile_service, "init_firestore"):
            result = get_profile("tim")

        self.assertIsNone(result)
        logger.info("✓ get_profile() returns None for missing document")

    def test_get_profile_raises_on_empty_user_id(self):
        """get_profile() raises ValueError for empty user_id."""
        with self.assertRaises(ValueError):
            get_profile("")
        logger.info("✓ get_profile() raises ValueError for empty user_id")


class TestUpdateProfile(unittest.TestCase):

    def _patch_ref(self, mock_ref):
        return patch.object(profile_service, "_profile_ref", return_value=mock_ref)

    def test_update_profile_uses_dot_notation(self):
        """update_profile() calls .update() with Firestore dot-notation keys."""
        existing_data = {
            "user_id": "tim",
            "athlete": {"current_weight_kg": 80.0},
            "nutrition": {},
            "training": {},
            "preferences": {},
            "coaching_rules": {},
        }
        mock_doc_before = _make_mock_doc(exists=True, data=existing_data)
        updated_data = {**existing_data, "athlete": {"current_weight_kg": 79.0}}
        mock_doc_after = _make_mock_doc(exists=True, data=updated_data)

        mock_ref = MagicMock()
        mock_ref.get.side_effect = [mock_doc_before, mock_doc_after]

        with self._patch_ref(mock_ref), patch.object(profile_service, "init_firestore"):
            result = update_profile("tim", {"athlete": {"current_weight_kg": 79.0}})

        mock_ref.update.assert_called_once()
        update_payload = mock_ref.update.call_args[0][0]
        self.assertIn("athlete.current_weight_kg", update_payload)
        self.assertAlmostEqual(update_payload["athlete.current_weight_kg"], 79.0)
        # updated_at sentinel must be included
        self.assertIn("updated_at", update_payload)
        logger.info("✓ update_profile() uses Firestore dot-notation and sets updated_at")

    def test_update_profile_raises_when_no_existing_doc(self):
        """update_profile() raises ValueError when profile does not exist."""
        mock_doc = _make_mock_doc(exists=False)
        mock_ref = _make_mock_ref(mock_doc)

        with self._patch_ref(mock_ref), patch.object(profile_service, "init_firestore"):
            with self.assertRaises(ValueError) as ctx:
                update_profile("tim", {"athlete": {"current_weight_kg": 79.0}})

        self.assertIn("create_profile", str(ctx.exception))
        logger.info("✓ update_profile() raises ValueError when profile does not exist")

    def test_update_profile_returns_refreshed_model(self):
        """update_profile() returns the re-fetched profile after writing."""
        existing_data = {
            "user_id": "tim",
            "athlete": {"current_weight_kg": 80.0},
            "nutrition": {"calories_avg_kcal": 3100},
            "training": {},
            "preferences": {},
            "coaching_rules": {},
        }
        updated_data = {**existing_data, "nutrition": {"calories_avg_kcal": 3000}}

        mock_ref = MagicMock()
        mock_ref.get.side_effect = [
            _make_mock_doc(exists=True, data=existing_data),  # pre-check
            _make_mock_doc(exists=True, data=updated_data),   # re-fetch after update
        ]

        with self._patch_ref(mock_ref), patch.object(profile_service, "init_firestore"):
            result = update_profile("tim", {"nutrition": {"calories_avg_kcal": 3000}})

        self.assertEqual(result.nutrition.calories_avg_kcal, 3000)
        logger.info("✓ update_profile() returns re-fetched model with updated values")


class TestGetOrCreateProfile(unittest.TestCase):

    def test_returns_existing_profile(self):
        """get_or_create_profile() returns the existing profile without creating."""
        existing = AthleteCoachingProfile(user_id="tim")

        with patch.object(profile_service, "get_profile", return_value=existing) as mock_get, \
             patch.object(profile_service, "create_profile") as mock_create:
            result = get_or_create_profile("tim")

        mock_get.assert_called_once_with("tim")
        mock_create.assert_not_called()
        self.assertEqual(result.user_id, "tim")
        logger.info("✓ get_or_create_profile() returns existing without creating")

    def test_creates_when_absent(self):
        """get_or_create_profile() calls create_profile() when none exists."""
        created = AthleteCoachingProfile(user_id="tim")

        with patch.object(profile_service, "get_profile", return_value=None), \
             patch.object(profile_service, "create_profile", return_value=created) as mock_create:
            result = get_or_create_profile("tim", overrides={"display_name": "Timothy"})

        mock_create.assert_called_once_with("tim", overrides={"display_name": "Timothy"})
        self.assertEqual(result.user_id, "tim")
        logger.info("✓ get_or_create_profile() creates when profile is absent")


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def run_all_tests() -> bool:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for cls in [
        TestAthleteCoachingProfileModel,
        TestHelpers,
        TestCreateProfile,
        TestGetProfile,
        TestUpdateProfile,
        TestGetOrCreateProfile,
    ]:
        suite.addTests(loader.loadTestsFromTestCase(cls))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
