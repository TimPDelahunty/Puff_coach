"""
Firestore JSON serialization utility.

Converts Firestore objects (like DatetimeWithNanoseconds) to JSON-serializable types.
Recursively handles dicts, lists, and nested Firestore objects.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)

try:
    from google.cloud.firestore_v1._helpers import DatetimeWithNanoseconds as FirestoreHelperDatetimeWithNanoseconds
except Exception:
    FirestoreHelperDatetimeWithNanoseconds = None

try:
    from google.api_core.datetime_helpers import DatetimeWithNanoseconds as ApiCoreDatetimeWithNanoseconds
except Exception:
    ApiCoreDatetimeWithNanoseconds = None


_FIRESTORE_DATETIME_TYPES = tuple(
    timestamp_type
    for timestamp_type in (
        FirestoreHelperDatetimeWithNanoseconds,
        ApiCoreDatetimeWithNanoseconds,
    )
    if timestamp_type is not None
)


def _serialize_datetime_like(value: Any) -> str:
    if hasattr(value, "rfc3339") and callable(value.rfc3339):
        return str(value.rfc3339())

    iso_str = value.isoformat()
    if iso_str.endswith("+00:00"):
        return f"{iso_str[:-6]}Z"
    if not iso_str.endswith("Z") and "+" not in iso_str and getattr(value, "tzinfo", None) is None:
        return f"{iso_str}Z"
    return iso_str


def serialize_firestore_response(obj: Any) -> Any:
    """
    Recursively convert Firestore objects to JSON-serializable types.
    
    Handles:
    - DatetimeWithNanoseconds -> ISO 8601 string
    - datetime -> ISO 8601 string
    - dicts -> recursively serialized dicts
    - lists -> recursively serialized lists
    - Firestore DocumentReference -> string representation
    - Firestore DocumentSnapshot -> to_dict() with serialization
    - other objects -> returned as-is (primitives, etc.)
    
    Args:
        obj: Object to serialize (typically a dict or Firestore object)
        
    Returns:
        JSON-serializable representation of the object
    """
    # Handle None
    if obj is None:
        return None

    # Handle known Firestore timestamp classes first.
    if _FIRESTORE_DATETIME_TYPES and isinstance(obj, _FIRESTORE_DATETIME_TYPES):
        try:
            return _serialize_datetime_like(obj)
        except Exception as e:
            logger.warning("Failed to serialize Firestore DatetimeWithNanoseconds: %s", e)
            return str(obj)

    # Handle Firestore/Google datetime-like objects before generic fallback.
    if hasattr(obj, "rfc3339") and callable(obj.rfc3339):
        try:
            return _serialize_datetime_like(obj)
        except Exception as e:
            logger.warning("Failed to serialize Firestore timestamp-like object: %s", e)
            return str(obj)

    # Handle standard datetime objects and datetime subclasses.
    if isinstance(obj, datetime):
        try:
            return _serialize_datetime_like(obj)
        except Exception as e:
            logger.warning("Failed to serialize datetime: %s", e)
            return str(obj)
    
    # Handle dicts (most common case for Firestore data)
    if isinstance(obj, dict):
        return {key: serialize_firestore_response(value) for key, value in obj.items()}
    
    # Handle lists
    if isinstance(obj, list):
        return [serialize_firestore_response(item) for item in obj]
    
    # Handle Firestore DocumentSnapshot
    if type(obj).__name__ == "DocumentSnapshot":
        try:
            if hasattr(obj, "to_dict"):
                data = obj.to_dict()
                return serialize_firestore_response(data)
            elif hasattr(obj, "get"):
                # Fallback: try to get dict-like access
                return str(obj)
        except Exception as e:
            logger.warning("Failed to serialize DocumentSnapshot: %s", e)
            return str(obj)
    
    # Handle Firestore DocumentReference
    if type(obj).__name__ == "DocumentReference":
        try:
            if hasattr(obj, "path"):
                return obj.path
            return str(obj)
        except Exception as e:
            logger.warning("Failed to serialize DocumentReference: %s", e)
            return str(obj)
    
    # Handle tuples (convert to lists for JSON compatibility)
    if isinstance(obj, tuple):
        return [serialize_firestore_response(item) for item in obj]
    
    # Primitives: int, float, str, bool - return as-is
    if isinstance(obj, (int, float, str, bool)):
        return obj
    
    # Unknown type - convert to string
    logger.debug("Unknown type for serialization: %s, converting to string", type(obj).__name__)
    return str(obj)
