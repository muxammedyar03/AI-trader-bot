from __future__ import annotations

import logging
import os
import urllib.parse
import urllib.request

log = logging.getLogger("notify")


def send(text: str) -> None:
    """Telegram faqat xabar beradi, buyruq qabul qilmaydi. Xatosi savdoni to'xtatmaydi."""
    log.info(text)
    tok, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return
    try:
        body = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", body, timeout=10).close()
    except Exception as e:  # noqa: BLE001
        log.warning("Telegram xatosi: %s", type(e).__name__)  # URL'da token bor, chop etilmaydi
