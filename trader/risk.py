"""Xavf qo'riqchisi. Claude'dan mustaqil, uni chetlab o'tadigan yo'l yo'q.

Har bir shart rad etish uchun yozilgan: ma'lumot yetishmasa ham javob "yo'q".
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .config import RiskCfg


@dataclass
class OpenPos:
    ticket: int
    symbol: str
    side: str
    volume: float
    entry: float
    sl: float
    tp: float
    profit: float
    risk_money: float        # hozirgi narxdan stopgacha yo'qoladigan pul
    currencies: tuple[str, ...] = ()
    opened: int = 0


@dataclass
class Ticket:
    symbol: str
    side: str
    entry: float
    stop: float
    target: float
    rr: float
    spread: float
    loss_per_lot: float      # stop ursa 1 lotdagi zarar, hisob valyutasida
    margin_per_lot: float
    vol_min: float
    vol_step: float
    vol_max: float
    currencies: tuple[str, ...] = ()
    kind: str = "forex"


@dataclass
class Account:
    equity: float
    day_start_equity: float
    peak_equity: float
    trades_today: int
    halted: str = ""
    positions: list[OpenPos] = field(default_factory=list)


@dataclass
class Verdict:
    ok: bool
    reason: str
    volume: float = 0.0
    risk_money: float = 0.0


def capital(cfg: RiskCfg, equity: float) -> float:
    return max(0.0, min(cfg.capital_cap, equity))


def day_loss(a: Account) -> float:
    return max(0.0, a.day_start_equity - a.equity)


def daily_limit(cfg: RiskCfg, a: Account) -> float:
    return capital(cfg, a.day_start_equity) * cfg.daily_loss_pct / 100


def breached(cfg: RiskCfg, a: Account) -> str:
    """Hamma pozitsiyani yopib to'xtash kerakmi: '', 'daily' yoki 'drawdown'."""
    if a.peak_equity - a.equity >= capital(cfg, a.peak_equity) * cfg.max_drawdown_pct / 100:
        return "drawdown"
    if day_loss(a) >= daily_limit(cfg, a):
        return "daily"
    return ""


def _usd(side: str, cur: tuple[str, ...]) -> int:
    """USD yo'nalishi: +1 long USD, -1 short USD, 0 yo'q (faqat valyuta juftligi)."""
    if len(cur) != 2 or "USD" not in cur:
        return 0
    long_base = 1 if side == "buy" else -1
    return long_base if cur[0] == "USD" else -long_base


def check(cfg: RiskCfg, a: Account, t: Ticket) -> Verdict:
    def no(why: str) -> Verdict:
        return Verdict(False, why)

    nums = [a.equity, a.day_start_equity, a.peak_equity, t.entry, t.stop, t.target, t.rr, t.spread,
            t.loss_per_lot, t.margin_per_lot, t.vol_min, t.vol_step, t.vol_max]
    if not all(isinstance(n, (int, float)) and math.isfinite(n) for n in nums):
        return no("неполные данные")
    if a.halted:
        return no(f"торговля остановлена: {a.halted}")
    if b := breached(cfg, a):
        return no(f"достигнут лимит: {b}")
    if a.trades_today >= cfg.max_trades_per_day:
        return no("исчерпан дневной лимит сделок")
    if len(a.positions) >= cfg.max_open_positions:
        return no("достигнут лимит открытых позиций")
    if any(p.symbol == t.symbol for p in a.positions):
        return no("по этому инструменту уже есть позиция")
    u = _usd(t.side, t.currencies)
    if u and any(_usd(p.side, p.currencies) == u for p in a.positions):
        return no("уже есть позиция в ту же сторону по USD")

    s = 1 if t.side == "buy" else -1
    dist = (t.entry - t.stop) * s
    if t.side not in ("buy", "sell") or dist <= 0 or (t.target - t.entry) * s <= 0:
        return no("стоп или цель с неверной стороны")
    if t.rr < cfg.min_rr - 1e-6:
        return no(f"слабое соотношение прибыль/риск: {t.rr:.2f}")
    if t.spread < 0 or t.spread / dist * 100 > cfg.max_spread_to_stop_pct:
        return no(f"спред слишком велик относительно стопа: {t.spread / dist * 100:.0f}%")
    if min(t.loss_per_lot, t.margin_per_lot, t.vol_min, t.vol_step) <= 0:
        return no("некорректные данные об объёме от брокера")

    cap = capital(cfg, a.equity)
    budget = cap * cfg.risk_per_trade_pct / 100
    # Eng yomon holat: hamma ochiq stop ham, yangisi ham uriladi
    open_risk = sum(max(0.0, p.risk_money) for p in a.positions)
    room = daily_limit(cfg, a) - day_loss(a) - open_risk
    budget = min(budget, room)
    if budget <= 0:
        return no("дневной лимит риска уже занят")

    steps = math.floor(budget / t.loss_per_lot / t.vol_step + 1e-9)
    vol = min(steps * t.vol_step, t.vol_max)
    if vol < t.vol_min - 1e-12:
        return no(f"риск минимального лота {t.vol_min * t.loss_per_lot:.2f} больше допустимого {budget:.2f}")
    if vol * t.margin_per_lot > cap * cfg.max_margin_pct / 100:
        return no("слишком большая маржа")
    vol = round(vol, 8)
    return Verdict(True, "ok", vol, vol * t.loss_per_lot)
