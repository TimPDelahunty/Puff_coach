"""
Google Firestore database integration.
Manages data persistence for meal plans, user preferences, and nutrition logs.
"""

import logging
import os
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional, Dict, Any

from firebase_admin import credentials, firestore as admin_firestore, initialize_app
from google.cloud.exceptions import GoogleCloudError

from config import GOOGLE_PROJECT_ID
from models.user_data import (
    AthleteProfile,
    GenerationHistoryEntry,
    MealHistoryEntry,
    NutritionTargets,
    Preferences,
    TrainingPlan,
    UserRoot,
    WeeklyPlan,
)


# Configure logging
logger = logging.getLogger(__name__)

# Firestore database client (lazy initialization)
_db: Optional[admin_firestore.Client] = None

DEFAULT_USER_ID = "tim"
USERS_COLLECTION = "users"



def init_firestore() -> admin_firestore.Client:
    """
    Initialize the Firestore database client using Firebase Admin SDK.

    Prefers Google Cloud Application Default Credentials (Cloud Run service account,
    local ADC via GOOGLE_APPLICATION_CREDENTIALS, gcloud auth application-default, etc.).
    Falls back to a local service account JSON in credentials/ only for developer machines.
    Implements singleton pattern - only initializes once.

    Returns:
        admin_firestore.Client: Initialized Firestore client.

    Raises:
        ValueError: If required environment variables are missing or Firestore cannot be initialized.
    """
    global _db

    if _db is not None:
        logger.debug("Firestore client already initialized, returning cached instance")
        return _db

    if not GOOGLE_PROJECT_ID:
        raise ValueError(
            "GOOGLE_PROJECT_ID is not set. Please add it to your .env file."
        )

    try:
        logger.info("Initializing Firebase Admin SDK...")
        logger.info(f"Connecting to project: {GOOGLE_PROJECT_ID}")

        # Local developer fallback: a service account JSON placed under credentials/
        # or pointed to by GOOGLE_APPLICATION_CREDENTIALS. This keeps local dev working
        # while still allowing Cloud Run to use ADC via its service account.
        credentials_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
        if not credentials_path:
            credentials_dir = Path("credentials")
            if credentials_dir.exists():
                json_files = list(credentials_dir.glob("*.json"))
                if json_files:
                    credentials_path = str(json_files[0])
                    logger.info(f"Auto-detected local credentials file: {credentials_path}")

        if credentials_path:
            credentials_file = Path(credentials_path)
            if not credentials_file.exists():
                raise ValueError(
                    f"GOOGLE_APPLICATION_CREDENTIALS file not found at: {credentials_path}\n"
                    "Please verify the path exists and file permissions are correct."
                )

            logger.info(f"Using local service account JSON for development: {credentials_path}")
            cred = credentials.Certificate(str(credentials_file))
            initialize_app(cred, {"projectId": GOOGLE_PROJECT_ID})
        else:
            # Production/Cloud Run path: Application Default Credentials (service account).
            cred = credentials.ApplicationDefault()
            initialize_app(cred, {"projectId": GOOGLE_PROJECT_ID})
            logger.info("Using Application Default Credentials")

        _db = admin_firestore.client()

        logger.info("Firebase Admin SDK initialized successfully")
        logger.info("Firestore client ready")
        return _db

    except Exception as e:
        logger.error(f"Failed to initialize Firestore: {type(e).__name__}: {e}")
        raise ValueError(f"Failed to initialize Firestore: {str(e)}") from e


def _initialize_firestore() -> admin_firestore.Client:
    """
    Internal wrapper for singleton Firestore client initialization.
    Calls init_firestore() to maintain backward compatibility.
    """
    return init_firestore()


def _validate_user_id(user_id: str) -> str:
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id must be a non-empty string")

    normalized = user_id.strip()
    if not normalized:
        raise ValueError("user_id must not be blank")

    if "/" in normalized:
        raise ValueError("user_id must not contain '/'")

    return normalized


def initialize_user_data_architecture(user_id: str = DEFAULT_USER_ID) -> str:
    """
    Initialize persistent user-memory architecture under users/{userId}.

    Creates/merges:
    - users/{userId}
    - users/{userId}/profile/current
    - users/{userId}/nutritionTargets/current
    - users/{userId}/preferences/current
    - users/{userId}/trainingPlans/current
    - users/{userId}/weeklyPlans/{weekId}
    - users/{userId}/mealHistory/_bootstrap
    - users/{userId}/generationHistory/_bootstrap

    Args:
        user_id: Athlete user id. Defaults to "tim".

    Returns:
        str: The normalized user id that was initialized.
    """
    normalized_user_id = _validate_user_id(user_id)

    try:
        logger.info("Initializing Firestore user architecture for user_id=%s", normalized_user_id)
        db = _initialize_firestore()

        user_ref = db.collection(USERS_COLLECTION).document(normalized_user_id)
        now = admin_firestore.SERVER_TIMESTAMP

        # Bootstrap week scaffold for the current Monday-Sunday block.
        today = date.today()
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=6)
        week_id = week_start.strftime("%Y-%m-%d")

        user_payload = UserRoot(user_id=normalized_user_id).to_firestore()
        profile_payload = AthleteProfile(user_id=normalized_user_id).to_firestore()
        targets_payload = NutritionTargets(profile_id="current").to_firestore()
        preferences_payload = Preferences(profile_id="current").to_firestore()
        training_payload = TrainingPlan(plan_id="current").to_firestore()
        weekly_payload = WeeklyPlan(
            week_id=week_id,
            week_start_date=week_start.strftime("%Y-%m-%d"),
            week_end_date=week_end.strftime("%Y-%m-%d"),
            status="draft",
        ).to_firestore()
        meal_history_payload = MealHistoryEntry(
            entry_id="_bootstrap",
            date=today.strftime("%Y-%m-%d"),
            source="migration",
        ).to_firestore()
        generation_history_payload = GenerationHistoryEntry(
            generation_id="_bootstrap",
            generation_type="bootstrap",
            status="success",
            model="not_applicable",
            prompt_version="not_applicable",
            output_refs={"week_id": week_id},
        ).to_firestore()

        batch = db.batch()

        batch.set(
            user_ref,
            {
                **user_payload,
                "created_at": now,
                "updated_at": now,
            },
            merge=True,
        )

        batch.set(
            user_ref.collection("profile").document("current"),
            {
                **profile_payload,
                "updated_at": now,
            },
            merge=True,
        )

        batch.set(
            user_ref.collection("nutritionTargets").document("current"),
            {
                **targets_payload,
                "updated_at": now,
            },
            merge=True,
        )

        batch.set(
            user_ref.collection("preferences").document("current"),
            {
                **preferences_payload,
                "updated_at": now,
            },
            merge=True,
        )

        batch.set(
            user_ref.collection("trainingPlans").document("current"),
            {
                **training_payload,
                "updated_at": now,
            },
            merge=True,
        )

        batch.set(
            user_ref.collection("weeklyPlans").document(week_id),
            {
                **weekly_payload,
                "generated_at": now,
                "updated_at": now,
                "source": "bootstrap",
            },
            merge=True,
        )

        batch.set(
            user_ref.collection("mealHistory").document("_bootstrap"),
            {
                **meal_history_payload,
                "recorded_at": now,
            },
            merge=True,
        )

        batch.set(
            user_ref.collection("generationHistory").document("_bootstrap"),
            {
                **generation_history_payload,
                "generated_at": now,
            },
            merge=True,
        )

        batch.commit()
        logger.info("User architecture initialized successfully for user_id=%s", normalized_user_id)
        return normalized_user_id

    except GoogleCloudError as e:
        logger.error("Firestore API error initializing user architecture: %s: %s", type(e).__name__, e)
        raise ValueError(f"Failed to initialize user data architecture: {str(e)}") from e

    except Exception as e:
        logger.error("Unexpected error initializing user architecture: %s: %s", type(e).__name__, e)
        raise ValueError(f"Unexpected error initializing user data architecture: {str(e)}") from e


def _validate_plan_dict(plan: Dict[str, Any]) -> None:
    if not plan or not isinstance(plan, dict):
        raise ValueError("Plan must be a non-empty dictionary")


def _normalize_plan_date(plan_date: Optional[str]) -> str:
    if plan_date is None:
        return datetime.now().strftime("%Y-%m-%d")

    try:
        datetime.strptime(plan_date, "%Y-%m-%d")
        return plan_date
    except ValueError as e:
        raise ValueError(
            f"Invalid date format: {plan_date}. Expected YYYY-MM-DD format."
        ) from e


def _get_week_start(plan: Dict[str, Any]) -> str:
    week_start = plan.get("week_start")
    if isinstance(week_start, str) and week_start:
        return week_start

    today = date.today()
    monday = today - timedelta(days=today.weekday())
    return monday.strftime("%Y-%m-%d")


def save_weekly_meal_plan(plan: Dict[str, Any]) -> str:
    """
    Save a weekly meal plan to Firestore.

    The plan is stored under meal_plans/YYYY-MM-DD with the following fields:
    - created_at
    - week_start
    - meal_plan

    Args:
        plan (Dict[str, Any]): The weekly meal plan payload.

    Returns:
        str: The document ID for the saved plan.

    Raises:
        ValueError: If the payload is invalid.
    """
    _validate_plan_dict(plan)
    plan_date = datetime.now().strftime("%Y-%m-%d")
    week_start = _get_week_start(plan)

    try:
        logger.info("Saving weekly meal plan to Firestore...")
        db = _initialize_firestore()

        doc_ref = db.collection("meal_plans").document(plan_date)
        doc_ref.set(
            {
                "created_at": admin_firestore.SERVER_TIMESTAMP,
                "week_start": week_start,
                "meal_plan": plan,
                # Preserve legacy top-level plan fields for compatibility
                "days": plan.get("days", []),
                "shopping_list": plan.get("shopping_list", {}),
                "weekly_overview": plan.get("weekly_overview", {}),
                "weekly_totals": plan.get("weekly_totals", {}),
            },
            merge=True,
        )

        logger.info(f"Weekly meal plan saved successfully under document {plan_date}")
        return plan_date

    except GoogleCloudError as e:
        logger.error(f"Firestore API error saving meal plan: {type(e).__name__}: {e}")
        raise ValueError(f"Failed to save meal plan to Firestore: {str(e)}") from e

    except Exception as e:
        logger.error(f"Unexpected error saving meal plan: {type(e).__name__}: {e}")
        raise ValueError(f"Unexpected error saving weekly meal plan: {str(e)}") from e


def get_latest_meal_plan() -> Dict[str, Any]:
    """
    Retrieve the newest weekly meal plan from Firestore.

    Returns:
        Dict[str, Any]: The latest meal plan document data.

    Raises:
        ValueError: If no meal plans exist or Firestore retrieval fails.
    """
    try:
        logger.info("Retrieving latest weekly meal plan from Firestore...")
        db = _initialize_firestore()

        query = (
            db.collection("meal_plans")
            .order_by("created_at", direction=admin_firestore.Query.DESCENDING)
            .limit(1)
        )
        docs = list(query.stream())

        if not docs:
            raise ValueError("No meal plans found in Firestore")

        latest_doc = docs[0]
        logger.info(f"Latest meal plan retrieved: {latest_doc.id}")
        return latest_doc.to_dict() or {}

    except GoogleCloudError as e:
        logger.error(f"Firestore API error retrieving latest meal plan: {type(e).__name__}: {e}")
        raise ValueError(f"Failed to retrieve latest meal plan from Firestore: {str(e)}") from e

    except Exception as e:
        logger.error(f"Unexpected error retrieving latest meal plan: {type(e).__name__}: {e}")
        raise ValueError(f"Unexpected error retrieving latest meal plan: {str(e)}") from e


def get_today_meals() -> Dict[str, Any]:
    """
    Return only today's meals from the latest weekly meal plan.

    Returns:
        Dict[str, Any]: Today's meal summary including day, meals, and daily totals.

    Raises:
        ValueError: If there is no latest meal plan or today's entry cannot be found.
    """
    latest_plan = get_latest_meal_plan()
    today_name = datetime.now().strftime("%A")
    today_date = datetime.now().strftime("%Y-%m-%d")

    plan_payload = latest_plan.get("meal_plan")
    if not isinstance(plan_payload, dict):
        plan_payload = latest_plan

    days = plan_payload.get("days")
    if not isinstance(days, list):
        raise ValueError("Latest meal plan does not contain a valid days list")

    today_entry = None
    for entry in days:
        if not isinstance(entry, dict):
            continue

        entry_day = entry.get("day") or entry.get("weekday")
        entry_date = entry.get("date")
        if entry_day == today_name or entry_date == today_date:
            today_entry = entry
            break

    if today_entry is None:
        raise ValueError(f"No meal entry found for {today_name} in the latest meal plan")

    meals = today_entry.get("meals")
    if meals is None:
        meals = []
    elif not isinstance(meals, list):
        raise ValueError("Today's meals are not stored as a list")

    daily_totals = today_entry.get("daily_totals")
    if daily_totals is None:
        daily_totals = {}
    elif not isinstance(daily_totals, dict):
        daily_totals = {
            key: value for key, value in today_entry.items()
            if key in {"calories", "protein", "carbs", "fat", "total_calories", "total_protein"}
        }

    logger.info(f"Today's meal plan found for {today_name}")
    return {
        "day": today_name,
        "meals": meals,
        "daily_totals": daily_totals,
    }


# Keep compatibility with existing main.py interface
save_weekly_plan = save_weekly_meal_plan


def get_weekly_plan(plan_date: str) -> Optional[Dict[str, Any]]:
    """
    Retrieve a weekly meal plan from Firestore by document ID.

    Args:
        plan_date (str): The date key to retrieve (YYYY-MM-DD format).

    Returns:
        Dict[str, Any]: The meal plan document data if found, otherwise None.

    Raises:
        ValueError: If date format is invalid.
    """
    if not plan_date or not isinstance(plan_date, str):
        raise ValueError("plan_date must be a non-empty string")

    try:
        datetime.strptime(plan_date, "%Y-%m-%d")
    except ValueError:
        raise ValueError(
            f"Invalid date format: {plan_date}. Expected YYYY-MM-DD format."
        )

    try:
        logger.info(f"Retrieving weekly meal plan for {plan_date}...")
        db = _initialize_firestore()
        doc = db.collection("meal_plans").document(plan_date).get()

        if doc.exists:
            logger.info(f"Successfully retrieved meal plan for {plan_date}")
            return doc.to_dict()

        logger.info(f"No meal plan found for {plan_date}")
        return None

    except GoogleCloudError as e:
        logger.error(f"Firestore API error: {type(e).__name__}: {e}")
        raise ValueError(f"Failed to retrieve meal plan from Firestore: {str(e)}") from e

    except Exception as e:
        logger.error(f"Unexpected error retrieving meal plan: {type(e).__name__}: {e}")
        raise ValueError(f"Unexpected error retrieving meal plan: {str(e)}") from e


def save_test_document() -> None:
    """
    Save a test document to Firestore to verify connectivity.

    Writes to collection "test", document "connection_test" with:
    {
        "status": "connected",
        "message": "Firestore connection successful"
    }

    Raises:
        ValueError: If the write operation fails.
    """
    try:
        logger.info("Saving test document to Firestore...")
        db = init_firestore()

        test_data = {
            "status": "connected",
            "message": "Firestore connection successful",
            "timestamp": admin_firestore.SERVER_TIMESTAMP,
        }

        db.collection("test").document("connection_test").set(test_data)
        logger.info("Test document saved successfully")

    except GoogleCloudError as e:
        logger.error(f"Firestore API error saving test document: {type(e).__name__}: {e}")
        raise ValueError(f"Failed to save test document: {str(e)}") from e

    except Exception as e:
        logger.error(f"Unexpected error saving test document: {type(e).__name__}: {e}")
        raise ValueError(f"Unexpected error saving test document: {str(e)}") from e


def read_test_document() -> Dict[str, Any]:
    """
    Read the test document from Firestore.

    Retrieves from collection "test", document "connection_test".

    Returns:
        Dict[str, Any]: The test document data.

    Raises:
        ValueError: If the document does not exist or read operation fails.
    """
    try:
        logger.info("Reading test document from Firestore...")
        db = init_firestore()

        doc = db.collection("test").document("connection_test").get()

        if not doc.exists:
            raise ValueError("Test document does not exist in Firestore")

        doc_data = doc.to_dict()
        logger.info("Test document read successfully")
        return doc_data

    except GoogleCloudError as e:
        logger.error(f"Firestore API error reading test document: {type(e).__name__}: {e}")
        raise ValueError(f"Failed to read test document: {str(e)}") from e

    except Exception as e:
        logger.error(f"Unexpected error reading test document: {type(e).__name__}: {e}")
        raise ValueError(f"Unexpected error reading test document: {str(e)}") from e
