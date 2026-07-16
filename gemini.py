"""
Google Gemini 2.5 Flash API integration.
Handles LLM calls for meal planning and nutrition analysis.
"""

import json
import logging
from pathlib import Path
from typing import Optional, Dict, Any

from google import genai
from google.genai import types

from config import GEMINI_API_KEY


# Model configuration
GEMINI_MODEL = "models/gemini-flash-latest"

# Configure logging
logger = logging.getLogger(__name__)


def _load_system_prompt() -> str:
    """
    Load the Puff triathlon coach system prompt from prompts/puff_coach.txt.

    Returns:
        str: The system prompt content.

    Raises:
        FileNotFoundError: If the prompt file is not found.
        ValueError: If the prompt file is empty.
    """
    prompt_path = Path(__file__).parent / "prompts" / "puff_coach.txt"

    if not prompt_path.exists():
        raise FileNotFoundError(
            f"System prompt file not found at {prompt_path}. "
            "Please create prompts/puff_coach.txt with the Puff coach instructions."
        )

    prompt_content = prompt_path.read_text().strip()

    if not prompt_content:
        raise ValueError(
            f"System prompt file at {prompt_path} is empty. "
            "Please add Puff coach instructions to prompts/puff_coach.txt."
        )

    return prompt_content


def _initialize_client() -> genai.Client:
    """
    Initialize the Gemini API client.

    Returns:
        genai.Client: Configured Gemini client instance.

    Raises:
        ValueError: If API key is missing or invalid.
    """
    if not GEMINI_API_KEY:
        raise ValueError(
            "GEMINI_API_KEY is not set. "
            "Please add it to your .env file."
        )

    return genai.Client(api_key=GEMINI_API_KEY)


def generate_weekly_meal_plan(
    user_preferences: Optional[str] = None,
    dietary_restrictions: Optional[str] = None,
    calorie_target: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Generate a weekly meal plan using Google Gemini 2.5 Flash.

    Args:
        user_preferences (str, optional): User's food preferences.
        dietary_restrictions (str, optional): Dietary restrictions (e.g., vegan, gluten-free).
        calorie_target (int, optional): Daily calorie target.

    Returns:
        Dict[str, Any]: Parsed JSON response containing the meal plan.

    Raises:
        FileNotFoundError: If the system prompt file is missing.
        ValueError: If API key is missing or response is invalid.
        json.JSONDecodeError: If the response cannot be parsed as JSON.
        Exception: For other API-related errors.
    """
    try:
        # Load system prompt
        logger.info("Loading system prompt...")
        system_prompt = _load_system_prompt()

        # Initialize Gemini client
        logger.info("Initializing Gemini API client...")
        client = _initialize_client()

        # Build user request
        user_request = "Generate a weekly meal plan"

        if user_preferences:
            user_request += f" with preferences: {user_preferences}"
        if dietary_restrictions:
            user_request += f" and dietary restrictions: {dietary_restrictions}"
        if calorie_target:
            user_request += f" targeting {calorie_target} calories per day"

        user_request += (
            ". Return ONLY valid JSON with no markdown formatting or code blocks. "
            "JSON only, nothing else."
        )

        logger.info(f"Sending request to Gemini: {user_request}")

        # Call Gemini API
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[system_prompt, user_request],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
            ),
        )

        # Extract response text
        if hasattr(response, "text") and response.text:
            response_text = response.text.strip()
        else:
            raise ValueError("Empty response from Gemini API")

        logger.debug(f"Raw response: {response_text[:200]}...")

        # Parse JSON response
        try:
            meal_plan = json.loads(response_text)
            logger.info("Successfully generated meal plan")
            return meal_plan

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse Gemini response as JSON: {e}")
            logger.error(f"Response was: {response_text}")
            raise ValueError(
                f"Gemini did not return valid JSON. Response: {response_text[:500]}"
            ) from e

    except FileNotFoundError as e:
        logger.error(f"Configuration error: {e}")
        raise

    except ValueError as e:
        logger.error(f"Validation error: {e}")
        raise

    except Exception as e:
        logger.error(f"Unexpected error calling Gemini API: {type(e).__name__}: {e}")
        raise ValueError(f"Failed to generate meal plan: {str(e)}") from e
