"""
Athlete coaching profile service.

Manages the persistent coaching profile document at:
    users/{userId}/coachingProfile/current

Public API:
    create_profile(user_id, overrides)  -> AthleteCoachingProfile
    get_profile(user_id)                -> AthleteCoachingProfile | None
    update_profile(user_id, updates)    -> AthleteCoachingProfile
    get_or_create_profile(user_id)      -> AthleteCoachingProfile

All functions return an AthleteCoachingProfile Pydantic model.
Firestore read/write concerns are fully contained here.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from firebase_admin import firestore as admin_firestore

from firestore import USERS_COLLECTION, init_firestore
from models.athlete_profile import (
    AthleteCoachingProfile,
    AthleteInfo,
    CoachingRules,
    NutritionInfo,
    PreferencesInfo,
    TrainingInfo,
)

logger = logging.getLogger(__name__)

COACHING_PROFILE_COLLECTION = "coachingProfile"
COACHING_PROFILE_DOCUMENT = "current"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _profile_ref(db: admin_firestore.Client, user_id: str):
    """Return the DocumentReference for users/{user_id}/coachingProfile/current."""
    return (
        db.collection(USERS_COLLECTION)
        .document(user_id)
        .collection(COACHING_PROFILE_COLLECTION)
        .document(COACHING_PROFILE_DOCUMENT)
    )


def _doc_to_profile(doc: Any, user_id: str) -> AthleteCoachingProfile:
    """Convert a Firestore DocumentSnapshot to an AthleteCoachingProfile model."""
    data: Dict[str, Any] = doc.to_dict() or {}
    data["user_id"] = user_id
    return AthleteCoachingProfile.model_validate(data)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def create_profile(
    user_id: str,
    overrides: Optional[Dict[str, Any]] = None,
) -> AthleteCoachingProfile:
    """
    Create a new coaching profile for the athlete with default values.

    If the document already exists it will be overwritten (full replace).
    Use update_profile() to merge partial changes into an existing document.

    Args:
        user_id:   Firestore user document ID (e.g. "tim").
        overrides: Optional dict of top-level or nested field overrides that
                   are deep-merged over the defaults before saving.
                   Example: {"athlete": {"current_weight_kg": 79.5}}

    Returns:
        The created AthleteCoachingProfile.

    Raises:
        ValueError: If user_id is empty.
    """
    if not user_id or not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id must be a non-empty string")

    user_id = user_id.strip()

    # Build profile with defaults then apply any overrides.
    profile_data: Dict[str, Any] = {"user_id": user_id}
    if overrides:
        profile_data = _deep_merge(profile_data, overrides)

    profile = AthleteCoachingProfile.model_validate(profile_data)

    now = _now_utc()
    doc_data = profile.to_firestore()
    doc_data["created_at"] = admin_firestore.SERVER_TIMESTAMP
    doc_data["updated_at"] = admin_firestore.SERVER_TIMESTAMP

    db = init_firestore()
    _profile_ref(db, user_id).set(doc_data)

    # Return with local timestamps so callers don't need to re-fetch.
    profile.created_at = now
    profile.updated_at = now

    logger.info("Created coaching profile for user_id=%s", user_id)
    return profile


def get_profile(user_id: str) -> Optional[AthleteCoachingProfile]:
    """
    Retrieve the coaching profile for an athlete.

    Args:
        user_id: Firestore user document ID.

    Returns:
        AthleteCoachingProfile if found, None if no document exists.

    Raises:
        ValueError: If user_id is empty.
    """
    if not user_id or not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id must be a non-empty string")

    user_id = user_id.strip()

    db = init_firestore()
    doc = _profile_ref(db, user_id).get()

    if not doc.exists:
        logger.info("No coaching profile found for user_id=%s", user_id)
        return None

    profile = _doc_to_profile(doc, user_id)
    logger.info("Retrieved coaching profile for user_id=%s", user_id)
    return profile


def update_profile(
    user_id: str,
    updates: Dict[str, Any],
) -> AthleteCoachingProfile:
    """
    Partially update an existing coaching profile.

    Only the fields present in `updates` are changed.  Nested sub-model
    fields are merged at the sub-model level (one level deep), not replaced
    wholesale.

    Example — update only the athlete's current weight:
        update_profile("tim", {"athlete": {"current_weight_kg": 79.0}})

    Args:
        user_id: Firestore user document ID.
        updates: Dict of fields to update.  Supports nested dicts for
                 sub-models (athlete, nutrition, training, preferences,
                 coaching_rules).

    Returns:
        The updated AthleteCoachingProfile (re-fetched from Firestore).

    Raises:
        ValueError: If user_id is empty or no profile exists.
    """
    if not user_id or not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id must be a non-empty string")

    user_id = user_id.strip()

    db = init_firestore()
    ref = _profile_ref(db, user_id)
    doc = ref.get()

    if not doc.exists:
        raise ValueError(
            f"No coaching profile found for user_id={user_id!r}. "
            "Call create_profile() first."
        )

    # Flatten nested updates into Firestore dot-notation paths so that
    # sub-model fields not mentioned in `updates` are preserved.
    flat_updates = _flatten_for_firestore(updates)
    flat_updates["updated_at"] = admin_firestore.SERVER_TIMESTAMP
    ref.update(flat_updates)

    # Re-fetch to return the authoritative post-update state.
    updated_doc = ref.get()
    profile = _doc_to_profile(updated_doc, user_id)
    logger.info("Updated coaching profile for user_id=%s fields=%s", user_id, list(updates.keys()))
    return profile


def get_or_create_profile(
    user_id: str,
    overrides: Optional[Dict[str, Any]] = None,
) -> AthleteCoachingProfile:
    """
    Return the existing coaching profile, or create one with defaults if absent.

    Args:
        user_id:   Firestore user document ID.
        overrides: Passed to create_profile() only when creating a new document.

    Returns:
        AthleteCoachingProfile — existing or freshly created.
    """
    profile = get_profile(user_id)
    if profile is not None:
        return profile
    logger.info("No profile found for user_id=%s — bootstrapping defaults.", user_id)
    return create_profile(user_id, overrides=overrides)


# ---------------------------------------------------------------------------
# Private serialisation helpers
# ---------------------------------------------------------------------------

def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """
    Recursively merge `override` into `base`.

    Nested dicts are merged rather than replaced.  Scalars and lists in
    `override` overwrite those in `base`.
    """
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _flatten_for_firestore(
    data: Dict[str, Any],
    prefix: str = "",
) -> Dict[str, Any]:
    """
    Convert a nested dict to Firestore dot-notation update paths.

    Example:
        {"athlete": {"current_weight_kg": 79.0}}
        ->
        {"athlete.current_weight_kg": 79.0}

    This ensures that updating a sub-field does not delete sibling fields.
    """
    flat: Dict[str, Any] = {}
    for key, value in data.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten_for_firestore(value, prefix=full_key))
        else:
            flat[full_key] = value
    return flat
