#!/usr/bin/env python3
"""Register the public PFA bot's webhook: <PUBLIC_BASE_URL>/pfa/telegram/webhook."""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.pfa.telegram_client import PfaTelegramClient, PfaTelegramError


async def _set(token: str, url: str, secret: str) -> None:
    client = PfaTelegramClient(token)
    try:
        await client.set_webhook(url, secret)
    finally:
        await client.aclose()


def main() -> int:
    token = os.getenv("PFA_TELEGRAM_BOT_TOKEN")
    public_base_url = os.getenv("PUBLIC_BASE_URL")
    secret = os.getenv("PFA_TELEGRAM_WEBHOOK_SECRET")
    for name, value in (
        ("PFA_TELEGRAM_BOT_TOKEN", token),
        ("PUBLIC_BASE_URL", public_base_url),
        ("PFA_TELEGRAM_WEBHOOK_SECRET", secret),
    ):
        if not value:
            print(f"Error: {name} is not set.")
            return 1

    webhook_url = f"{public_base_url.rstrip('/')}/pfa/telegram/webhook"
    try:
        asyncio.run(_set(token, webhook_url, secret))
    except PfaTelegramError as exc:
        # The error never contains the token.
        print(f"Failed to set the PFA Telegram webhook: {exc.description}.")
        return 1
    print(f"PFA Telegram webhook set successfully: {webhook_url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
