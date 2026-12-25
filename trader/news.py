"""Muhim yangiliklar taqvimi. Olinmasa None: chaqiruvchi yangi bitimni bloklaydi."""
from __future__ import annotations

import json
import logging
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from .config import NewsCfg

log = logging.getLogger("news")


class News:
    def __init__(self, cfg: NewsCfg, fetch=None):
        self.cfg, self._fetch = cfg, fetch or self._http
        self._events: list[dict] | None = None
        self._at = 0.0

    def _http(self) -> str:
        req = urllib.request.Request(self.cfg.url, headers={"User-Agent": "ai-trader/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read().decode()

    def _load(self) -> list[dict] | None:
        if self._events is not None and time.time() - self._at < 6 * 3600:
            return self._events
        try:
            raw = json.loads(self._fetch())
            ev = [{"time": datetime.fromisoformat(e["date"]).astimezone(timezone.utc),
                   "currency": str(e["country"]), "title": str(e["title"])[:80]}
                  for e in raw if e.get("impact") == "High"]
            # Eski hafta fayli "yangilik yo'q" degani emas
            newest = max(datetime.fromisoformat(e["date"]) for e in raw)
            if newest < datetime.now(timezone.utc) - timedelta(days=3):
                raise ValueError("календарь устарел")
            self._events, self._at = ev, time.time()
        except Exception as e:  # noqa: BLE001
            log.warning("не удалось получить календарь новостей: %s", e)
            self._events = None
        return self._events

    def upcoming(self, currencies, now: datetime | None = None, hours: int = 24) -> list[dict] | None:
        if not self.cfg.enabled:
            return []
        ev = self._load()
        if ev is None:
            return None
        now = now or datetime.now(timezone.utc)
        lo, hi = now - timedelta(minutes=self.cfg.block_minutes), now + timedelta(hours=hours)
        return [e for e in ev if e["currency"] in currencies and lo <= e["time"] <= hi]

    def blocked(self, currencies, now: datetime | None = None) -> str:
        now = now or datetime.now(timezone.utc)
        up = self.upcoming(currencies, now)
        if up is None:
            return "нет календаря новостей"
        for e in up:
            if abs((e["time"] - now).total_seconds()) <= self.cfg.block_minutes * 60:
                return f"скоро новость: {e['currency']} {e['title']}"
        return ""
