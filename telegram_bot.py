"""
Telegram Bot integration.
Sends meal plan notifications and updates to users.
"""

import asyncio
import logging
import threading
from typing import Any, Coroutine

from telegram import Bot, Message
from telegram.error import TelegramError

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID


# Configure logging
logger = logging.getLogger(__name__)


def _initialize_bot() -> Bot:
    """
    Initialize the Telegram Bot client.

    Returns:
        Bot: Configured Telegram bot instance.

    Raises:
        ValueError: If bot token is missing or invalid.
    """
    if not TELEGRAM_BOT_TOKEN:
        raise ValueError(
            "PUFF_TELEGRAM_BOT_TOKEN is not set. "
            "Please add it to your .env file."
        )

    return Bot(token=TELEGRAM_BOT_TOKEN)


def _run_coroutine_sync(coroutine: Coroutine[Any, Any, Any]) -> Any:
    """
    Run an async coroutine from sync code safely.

    - Uses asyncio.run() when no loop is running.
    - If already inside an event loop (e.g., FastAPI async endpoint),
      runs the coroutine in a separate thread with its own loop.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)

    result: dict[str, Any] = {}
    error: dict[str, BaseException] = {}

    def _runner() -> None:
        try:
            result["value"] = asyncio.run(coroutine)
        except BaseException as exc:  # pragma: no cover
            error["value"] = exc

    thread = threading.Thread(target=_runner, daemon=True)
    thread.start()
    thread.join()

    if "value" in error:
        raise error["value"]

    return result.get("value")


def send_message(message: str) -> Message:
    """
    Send a text message via Telegram bot.

    Args:
        message (str): The message text to send.

    Returns:
        Message: Telegram message object returned by the Telegram API.

    Raises:
        ValueError: If bot token, chat ID, or message is invalid.
        TelegramError: For Telegram API-related errors.
    """
    if not message or not message.strip():
        raise ValueError("Message cannot be empty")

    if not TELEGRAM_CHAT_ID:
        raise ValueError(
            "PUFF_TELEGRAM_CHAT_ID is not set. "
            "Please add it to your .env file."
        )

    try:
        logger.info("Initializing Telegram bot...")
        bot = _initialize_bot()

        logger.info(f"Sending message to chat {TELEGRAM_CHAT_ID}...")
        response = _run_coroutine_sync(
            bot.send_message(
                chat_id=TELEGRAM_CHAT_ID,
                text=message,
                parse_mode="HTML",
            )
        )

        if response:
            logger.info(f"Message sent successfully (message_id: {response.message_id})")
            return response
        else:
            logger.error("Failed to send message: No response from Telegram API")
            raise ValueError("Failed to send message: No response from Telegram API")

    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        raise

    except TelegramError as e:
        logger.error(f"Telegram API error: {type(e).__name__}: {e}")
        raise ValueError(f"Failed to send Telegram message: {str(e)}") from e

    except Exception as e:
        logger.error(f"Unexpected error sending Telegram message: {type(e).__name__}: {e}")
        raise ValueError(f"Unexpected error: {str(e)}") from e
