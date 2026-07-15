"""Authentication helper for automation endpoints."""

from fastapi import Request

from config import AUTOMATION_SECRET


def validate_automation_request(request: Request) -> bool:
    """
    Validate automation caller using X-Automation-Key.

    Returns:
        bool: True when authorized, False otherwise.
    """
    if not AUTOMATION_SECRET:
        return False

    key = request.headers.get("X-Automation-Key")
    return bool(key and key == AUTOMATION_SECRET)
