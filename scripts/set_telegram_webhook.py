#!/usr/bin/env python3
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main() -> int:
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    public_base_url = os.getenv("PUBLIC_BASE_URL")
    webhook_secret = os.getenv("TELEGRAM_WEBHOOK_SECRET")

    if not bot_token:
        print("Error: TELEGRAM_BOT_TOKEN is not set.")
        return 1
    if not public_base_url:
        print("Error: PUBLIC_BASE_URL is not set.")
        return 1

    webhook_url = f"{public_base_url.rstrip('/')}/telegram/webhook"
    payload = {"url": webhook_url}
    if webhook_secret:
        payload["secret_token"] = webhook_secret

    request = Request(
        url=f"https://api.telegram.org/bot{bot_token}/setWebhook",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=15) as response:
            body = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        print(f"Failed to set Telegram webhook: HTTP {exc.code}.")
        return 1
    except (OSError, URLError, json.JSONDecodeError):
        print("Failed to set Telegram webhook: request failed.")
        return 1

    if not body.get("ok", False):
        print("Failed to set Telegram webhook: Telegram returned an error.")
        return 1

    print(f"Telegram webhook set successfully: {webhook_url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
