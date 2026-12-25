"""Telegram'ni ulash: foydalanuvchi faqat tokenni kiritadi va botda Start bosadi, chat ID o'zi topiladi.

Havolada bir martalik kod bor: boshqa odam shu paytda botga yozsa ham, u ulanib qolmaydi.
Token faqat .env ga yoziladi, javob va xatolarda ko'rinmaydi.
"""
from __future__ import annotations

import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import segno

from .envfile import FIELDS


class TgError(RuntimeError):
    pass


def call(token: str, method: str, wait: float = 0, **params):
    """wait: getUpdates uchun uzoq kutish (soniya)."""
    if wait:
        params["timeout"] = int(wait)
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = urllib.parse.urlencode({k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items()}).encode()
    try:
        with urllib.request.urlopen(url, body, timeout=15 + wait) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (401, 404):
            raise TgError("Telegram не принял токен. Скопируйте его из @BotFather ещё раз.") from None
        if e.code == 409:
            raise TgError("Этот бот уже используется другой программой. Создайте для AI Trader отдельного бота.") from None
        if e.code == 403:
            raise TgError("Бот не может вам написать: откройте его в Telegram и нажмите Start.") from None
        raise TgError(f"Telegram ответил ошибкой {e.code}.") from None
    except (OSError, ValueError):  # sababda URL (token) bo'lishi mumkin: ko'rsatilmaydi
        raise TgError("Нет связи с Telegram. Проверьте интернет или VPN.") from None
    if not data.get("ok"):
        raise TgError("Telegram отклонил запрос.")
    return data["result"]


def qr_rows(text: str) -> list[str]:
    return ["".join("1" if v else "0" for v in row) for row in segno.make(text, micro=False).matrix]


class Pairing:
    LIFETIME = 600

    def __init__(self, save, api=call):
        self._save, self._api = save, api
        self._mu, self._run = threading.Lock(), 0
        self._state: dict = {"state": "idle"}
        self._pending: tuple[str, dict] | None = None

    def state(self) -> dict:
        with self._mu:
            return dict(self._state)

    def _set(self, run: int, **st) -> bool:
        with self._mu:
            if run != self._run:
                return False
            self._state = st
            return True

    def start(self, token: str) -> dict:
        token = token.strip()
        if not FIELDS["TELEGRAM_BOT_TOKEN"].fullmatch(token):
            raise TgError("Это не похоже на токен. Он выглядит так: 123456789:AAExample...")
        me = self._api(token, "getMe")
        if self._api(token, "getWebhookInfo").get("url"):
            raise TgError("Этот бот уже подключён к другому сервису. Создайте для AI Trader отдельного бота.")
        nonce = secrets.token_urlsafe(12)
        link = f"https://t.me/{me['username']}?start={nonce}"
        with self._mu:
            self._run += 1
            run, self._pending = self._run, None
            self._state = {"state": "waiting", "bot": me["username"], "link": link, "qr": qr_rows(link)}
        threading.Thread(target=self._poll, args=(run, token, nonce), daemon=True).start()
        return self.state()

    def cancel(self) -> None:
        with self._mu:
            self._run += 1
            self._state, self._pending = {"state": "idle"}, None

    def _poll(self, run: int, token: str, nonce: str) -> None:
        offset, end, fails = None, time.time() + self.LIFETIME, 0
        while time.time() < end and run == self._run:
            try:
                ups = self._api(token, "getUpdates", wait=20, allowed_updates=["message"],
                                **({} if offset is None else {"offset": offset}))
                fails = 0
            except TgError as e:
                fails += 1
                if fails >= 5:
                    self._set(run, state="error", error=str(e))
                    return
                time.sleep(2)
                continue
            for u in ups:
                offset = u["update_id"] + 1
                m = u.get("message") or {}
                chat, text = m.get("chat") or {}, (m.get("text") or "").strip()
                if chat.get("type") != "private" or not text.startswith("/start"):
                    continue
                if text == f"/start {nonce}":
                    self._finish(run, token, chat)
                    return
                self._offer(run, token, chat)
        self._set(run, state="expired")

    @staticmethod
    def _name(chat: dict) -> str:
        n = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or "без имени"
        return f"{n} (@{chat['username']})" if chat.get("username") else n

    def _offer(self, run: int, token: str, chat: dict) -> None:
        """Kodsiz /start: kimligini foydalanuvchi ilovada o'zi tasdiqlaydi."""
        with self._mu:
            if run == self._run:
                self._pending = (token, chat)
                self._state = {**self._state, "candidate": self._name(chat)}

    def confirm(self) -> None:
        with self._mu:
            p, run = self._pending, self._run
        if not p:
            raise TgError("Подтверждать нечего: нажмите Start в боте.")
        self._finish(run, *p)

    def _finish(self, run: int, token: str, chat: dict) -> None:
        with self._mu:
            if run != self._run:
                return
            self._run += 1
            self._pending = None
            self._save({"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_CHAT_ID": str(chat["id"])})
            self._state = {"state": "done", "name": self._name(chat)}
        try:
            self._api(token, "sendMessage", chat_id=str(chat["id"]),
                      text="✅ AI Trader подключён. Сюда будут приходить сообщения о сделках и остановках.")
        except TgError:
            pass
