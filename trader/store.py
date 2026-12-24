"""Holat va jurnal (SQLite). Bot qayta ishga tushsa ham limitlar saqlanadi."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS log(ts TEXT, kind TEXT, symbol TEXT, data TEXT);
        CREATE TABLE IF NOT EXISTS trades(ticket INTEGER PRIMARY KEY, account INTEGER, mode TEXT, symbol TEXT,
          strategy TEXT, side TEXT, volume REAL, entry REAL, sl REAL, tp REAL, risk REAL, reason TEXT,
          opened TEXT, closed TEXT, profit REAL);""")

    def get(self, k: str, default=None):
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r["v"]) if r else default

    def set(self, k: str, v) -> None:
        with self.db:
            self.db.execute("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                            (k, json.dumps(v)))

    def log(self, kind: str, symbol: str = "", **data) -> None:
        with self.db:
            self.db.execute("INSERT INTO log VALUES(?,?,?,?)",
                            (utcnow().isoformat(), kind, symbol, json.dumps(data, ensure_ascii=False, default=str)))

    # --- kun va limitlar ---
    def roll(self, account: int, equity: float) -> bool:
        """Yangi kun yoki yangi hisob bo'lsa hisoblagichlarni yangilaydi."""
        if self.get("account") != account:
            self.set("account", account)
            self.set("peak", equity)
            self.set("day", None)
            self.set("halted", "")
        self.set("peak", max(equity, self.get("peak", equity)))
        today = utcnow().date().isoformat()
        if self.get("day") == today:
            return False
        self.set("day", today)
        self.set("day_start", equity)
        self.set("trades_today", 0)
        self.set("calls_today", 0)
        if self.get("halted") == "daily":
            self.set("halted", "")
        return True

    def take_claude_call(self, limit: int) -> bool:
        n = self.get("calls_today", 0)
        if n >= limit:
            return False
        self.set("calls_today", n + 1)
        return True

    def add_tokens(self, i: int, o: int) -> None:
        self.set("tok_in", self.get("tok_in", 0) + i)
        self.set("tok_out", self.get("tok_out", 0) + o)

    # --- bitimlar ---
    def trade_opened(self, **t) -> None:
        t["opened"] = utcnow().isoformat()
        cols = ",".join(t)
        with self.db:
            self.db.execute(f"INSERT OR REPLACE INTO trades({cols}) VALUES({','.join('?' * len(t))})",
                            tuple(t.values()))

    def trade_closed(self, ticket: int, profit: float) -> None:
        with self.db:
            self.db.execute("UPDATE trades SET closed=?, profit=? WHERE ticket=?",
                            (utcnow().isoformat(), profit, ticket))

    def rows(self, sql: str, *a) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, a)]

    def demo_record(self) -> tuple[float, int]:
        """(birinchi demo bitimdan beri kunlar, yopilgan demo bitimlar)."""
        r = self.rows("SELECT MIN(opened) o, SUM(closed IS NOT NULL) n FROM trades WHERE mode='demo'")[0]
        if not r["o"]:
            return 0.0, 0
        return (utcnow() - datetime.fromisoformat(r["o"])).total_seconds() / 86400, r["n"] or 0
