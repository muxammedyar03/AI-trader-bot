"""Dashboard uchun ma'lumotlar: statistika, bot holati, MT5 tekshiruvi. Bazadan faqat o'qiydi."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import engine, lock
from ..broker import bridge_reachable, connect
from .session import Busy, NotReady, Session, terminal_running


def open_ro(db: Path) -> sqlite3.Connection | None:
    if not db.exists():
        return None
    c = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    return c


def kv(c: sqlite3.Connection | None, k: str, default=None):
    if c is None:
        return default
    try:
        r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    except sqlite3.Error:
        return default
    return json.loads(r["v"]) if r else default


def trade_rows(c: sqlite3.Connection | None) -> list[dict]:
    if c is None:
        return []
    try:
        return [dict(r) for r in c.execute("SELECT * FROM trades ORDER BY opened")]
    except sqlite3.Error:
        return []


def _ts(s: str) -> datetime:
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _closed(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("closed") and r.get("profit") is not None]


def summarize(rows: list[dict]) -> dict:
    rows = _closed(rows)
    pr = [r["profit"] for r in rows]
    wins, gl = [p for p in pr if p > 0], -sum(p for p in pr if p < 0)
    rs = [r["profit"] / r["risk"] for r in rows if r.get("risk")]
    return {
        "n": len(pr), "wins": len(wins),
        "win_rate": round(100 * len(wins) / len(pr), 1) if pr else None,
        "net": round(sum(pr), 2),
        "profit_factor": round(sum(wins) / gl, 2) if gl > 0 else None,
        "avg_r": round(sum(rs) / len(rs), 3) if rs else None,
        "best": round(max(pr), 2) if pr else None,
        "worst": round(min(pr), 2) if pr else None,
    }


def periods(rows: list[dict], now: datetime) -> dict:
    closed = _closed(rows)
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def since(t: datetime) -> list[dict]:
        return [r for r in closed if _ts(r["closed"]) >= t]

    return {"today": summarize(since(day0)), "week": summarize(since(now - timedelta(days=7))),
            "month": summarize(since(now - timedelta(days=30))), "all": summarize(closed)}


def _label(d: datetime, unit: str) -> str:
    if unit == "week":
        y, w, _ = d.isocalendar()
        return f"{y}, нед. {w:02d}"
    return d.strftime("%Y-%m" if unit == "month" else "%Y-%m-%d")


def buckets(rows: list[dict], unit: str, limit: int = 30) -> list[dict]:
    acc: dict[str, list] = {}
    for r in _closed(rows):
        a = acc.setdefault(_label(_ts(r["closed"]), unit), [0.0, 0])
        a[0] += r["profit"]
        a[1] += 1
    return [{"label": k, "profit": round(v[0], 2), "n": v[1]} for k, v in sorted(acc.items())[-limit:]]


def breakdown(rows: list[dict], key: str) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for r in _closed(rows):
        groups.setdefault(str(r.get(key) or "?"), []).append(r)
    out = [{"name": k, **summarize(v)} for k, v in groups.items()]
    return sorted(out, key=lambda x: -x["net"])


_TRADE_COLS = ("ticket", "symbol", "side", "strategy", "volume", "entry", "sl", "tp", "risk", "profit", "opened",
               "closed", "mode")


def _slim(r: dict) -> dict:
    return {k: r.get(k) for k in _TRADE_COLS}


def open_trades(rows: list[dict]) -> list[dict]:
    return [_slim(r) for r in rows if not r.get("closed")][::-1]


def recent_closed(rows: list[dict], n: int = 50) -> list[dict]:
    return [_slim(r) for r in sorted(_closed(rows), key=lambda r: r["closed"], reverse=True)[:n]]


def stats(c: sqlite3.Connection | None, now: datetime) -> dict:
    rows = trade_rows(c)
    return {"periods": periods(rows, now),
            "buckets": {u: buckets(rows, u, 30 if u == "day" else 12) for u in ("day", "week", "month")},
            "by_strategy": breakdown(rows, "strategy"), "by_symbol": breakdown(rows, "symbol"),
            "open": open_trades(rows), "recent": recent_closed(rows)}


ACTIVITY = ("scan", "skip", "candidate", "review", "rejected", "order_error", "halt", "manage")


def activity(c: sqlite3.Connection | None, n: int = 80) -> list[dict]:
    """Bot nima qilgani: nega bitim ochildi yoki ochilmadi."""
    if c is None:
        return []
    try:
        rows = c.execute(f"SELECT ts, kind, symbol, data FROM log WHERE kind IN ({','.join('?' * len(ACTIVITY))}) "
                         "ORDER BY rowid DESC LIMIT ?", (*ACTIVITY, n)).fetchall()
    except sqlite3.Error:
        return []
    return [{"ts": r["ts"], "kind": r["kind"], "symbol": r["symbol"], **json.loads(r["data"])} for r in rows]


def next_check(schedule: list[str], now: datetime) -> datetime | None:
    for add in (0, 1):
        for t in sorted(schedule):
            h, m = map(int, t.split(":"))
            dt = (now + timedelta(days=add)).replace(hour=h, minute=m, second=0, microsecond=0)
            if dt > now:
                return dt
    return None


def bot_state(home: Path, c: sqlite3.Connection | None) -> dict:
    return {
        "running": lock.is_held(home / "data" / "lock"),
        "stop_file": engine.STOP_FILE.exists(),
        "halted": kv(c, "halted", "") or "",
        "day": kv(c, "day"), "day_start": kv(c, "day_start"), "peak": kv(c, "peak"),
        "trades_today": kv(c, "trades_today", 0), "calls_today": kv(c, "calls_today", 0),
        "last_slot": kv(c, "last_slot", ""),
    }


def probe_mt5(cfg, connect_fn=connect, running_fn=terminal_running, reach_fn=bridge_reachable,
              session: Session | None = None) -> dict | None:
    """MT5 holati. Order yubormaydi. None = MT5 band (masalan tarix yuklanmoqda), eski natija qoladi."""
    ses = session or Session(connect_fn, running_fn, reach_fn)
    try:
        with ses.use(cfg, wait=1) as b:
            a = b.account()
            reason = b.ready()
            return {"state": "ok" if not reason else "not_ready", "message": reason, "demo": b.is_demo(),
                    "login": int(a.login), "server": str(a.server), "equity": float(a.equity),
                    "currency": str(a.currency)}
    except Busy:
        return None
    except NotReady as e:
        return {"state": e.state, "message": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"state": "error", "message": f"MetaTrader 5 не отвечает: {str(e)[:160]}"}


class Mt5Probe:
    """Tekshiruvni orqa oqimda bajaradi va natijani eslab qoladi: HTTP so'rov hech qachon kutib qolmaydi."""

    def __init__(self, ttl: float = 30, probe=probe_mt5):
        self.ttl, self._probe = ttl, probe
        self._mu = threading.Lock()
        self._res: dict = {"state": "unknown", "message": "Проверяю..."}
        self._at, self._busy = 0.0, False

    def get(self, cfg, force: bool = False) -> dict:
        with self._mu:
            if (force or time.time() - self._at > self.ttl) and not self._busy:
                self._busy = True
                threading.Thread(target=self._run, args=(cfg,), daemon=True).start()
            return {**self._res, "checking": self._busy}

    def _run(self, cfg) -> None:
        res = self._probe(cfg)
        with self._mu:
            self._res, self._at, self._busy = res or self._res, time.time(), False
