from __future__ import annotations

import logging
import os
import urllib.parse
import urllib.request

from dotenv import dotenv_values

from .config import HOME

log = logging.getLogger("notify")


def creds(home=HOME) -> tuple[str | None, str | None]:
    """Har safar .env dan o'qiladi: Telegram ulansa, botni qayta ishga tushirish shart emas."""
    v = dotenv_values(home / ".env") if (home / ".env").exists() else {}
    return tuple(v.get(k) or os.getenv(k) for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"))  # type: ignore


def send(text: str) -> None:
    """Telegram faqat xabar beradi, buyruq qabul qilmaydi. Xatosi savdoni to'xtatmaydi."""
    log.info(text)
    tok, chat = creds()
    if not (tok and chat):
        return
    try:
        body = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", body, timeout=10).close()
    except Exception as e:  # noqa: BLE001
        log.warning("ошибка Telegram: %s", type(e).__name__)  # URL'da token bor, chop etilmaydi
