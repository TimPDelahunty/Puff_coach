"""Telegram service for Puff automation layers."""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, Coroutine

from telegram import Bot, Message
from telegram.error import TelegramError

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID


logger = logging.getLogger(__name__)


def _initialize_bot() -> Bot:
	if not TELEGRAM_BOT_TOKEN:
		raise ValueError("PUFF_TELEGRAM_BOT_TOKEN is not set")
	return Bot(token=TELEGRAM_BOT_TOKEN)


def _run_coroutine_sync(coroutine: Coroutine[Any, Any, Any]) -> Any:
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
	if not message or not message.strip():
		raise ValueError("Message cannot be empty")

	if not TELEGRAM_CHAT_ID:
		raise ValueError("PUFF_TELEGRAM_CHAT_ID is not set")

	try:
		bot = _initialize_bot()
		response = _run_coroutine_sync(
			bot.send_message(
				chat_id=TELEGRAM_CHAT_ID,
				text=message,
				parse_mode="HTML",
			)
		)
		if not response:
			raise ValueError("Failed to send Telegram message")
		return response
	except TelegramError as e:
		logger.error("Telegram API error: %s: %s", type(e).__name__, e)
		raise ValueError(f"Failed to send Telegram message: {str(e)}") from e


__all__ = ["send_message"]
