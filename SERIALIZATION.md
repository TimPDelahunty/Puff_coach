# Firestore JSON Serialization Fix

## Problem
The automation API endpoints (`/automation/generate-week`, `/automation/send-today`, `/automation/send-week-summary`) were returning `TypeError: Object of type DatetimeWithNanoseconds is not JSON serializable` when Firestore documents containing timestamps were included in responses.

## Solution
Implemented a shared `firestore_serializer.py` utility that recursively converts Firestore objects to JSON-serializable types before returning HTTP responses.

## Changes

### 1. New File: `firestore_serializer.py`
A production-ready serialization utility that:
- Converts `DatetimeWithNanoseconds` to ISO 8601 strings
- Handles standard `datetime` objects
- Recursively processes dicts and lists
- Extracts Firestore `DocumentSnapshot` objects
- Converts `DocumentReference` objects to path strings
- Preserves primitive types and None values

**Key function:** `serialize_firestore_response(obj: Any) -> Any`

### 2. Updated: `main.py`
- Added import: `from firestore_serializer import serialize_firestore_response`
- Wrapped automation endpoint responses:
  - `POST /automation/generate-week`: `return serialize_firestore_response(result)`
  - `POST /automation/send-today`: `return serialize_firestore_response(result)`
  - `POST /automation/send-week-summary`: `return serialize_firestore_response(result)`

### 3. New File: `test_firestore_serializer.py`
Comprehensive validation script with 7 test cases:
- ✓ Standard datetime serialization
- ✓ Nested dict recursion
- ✓ List of dicts handling
- ✓ JSON serializability verification
- ✓ Automation response contract preservation
- ✓ None and primitive type handling
- ✓ Tuple to list conversion

**Run tests:** `python test_firestore_serializer.py`

### 4. Updated: `README.md`
Added "Firestore JSON Serialization" section explaining:
- What objects are serialized and how
- Why this is necessary (JSON compatibility)
- How to validate serialization works
- Testing instructions

## Response Contract Examples

All automation endpoint response contracts remain unchanged:

### Generate Week
```json
{
  "status": "success",
  "week_id": "2026-07-14",
  "generated_at": "2026-07-15 00:49:59 UTC"
}
```

### Send Today
```json
{
  "status": "sent",
  "date": "2026-07-15",
  "week_id": "2026-07-14"
}
```

### Send Week Summary
```json
{
  "status": "sent",
  "week_id": "2026-07-14"
}
```

## Timestamp Conversion Examples

```python
# Before (would fail JSON serialization)
DatetimeWithNanoseconds(2026, 7, 15, 0, 49, 59, 312000)

# After (JSON-serializable)
"2026-07-15T00:49:59.312000Z"
```

## Testing

Run the validation suite:
```bash
cd /home/tim/meal_planner
python test_firestore_serializer.py
```

Expected output: `SUCCESS: All 7 tests passed ✓`

## No Breaking Changes

- ✓ All existing business logic preserved
- ✓ Automation service functions unchanged
- ✓ Response contracts remain identical
- ✓ Error handling unchanged
- ✓ Logging unchanged
- ✓ Authentication logic unchanged

## Performance Notes

- Serialization is applied only at the HTTP response boundary
- Minimal overhead: recursive dict/list traversal only
- No Firestore API calls added
- No database operations affected
