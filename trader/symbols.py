"""Instrumentlar: broker nomlarini topish va kapital yetish-yetmasligini tekshirish. Order yubormaydi."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .broker import Broker, BrokerError
from .config import Config, SymbolCfg
from .strategies import MIN_BARS, features


@dataclass(frozen=True)
class Item:
    code: str
    title: str
    kind: str
    currencies: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    starter: bool = False


def _fx(code: str, title: str, starter: bool = False) -> Item:
    return Item(code, title, "forex", (code[:3], code[3:]), (), starter)


CATALOG = [
    _fx("EURUSD", "Евро / доллар", True), _fx("GBPUSD", "Фунт / доллар", True),
    _fx("USDJPY", "Доллар / иена", True), _fx("AUDUSD", "Австралийский доллар / доллар", True),
    _fx("USDCAD", "Доллар / канадский доллар", True), _fx("USDCHF", "Доллар / франк", True),
    _fx("NZDUSD", "Новозеландский доллар / доллар", True),
    _fx("EURGBP", "Евро / фунт"), _fx("EURJPY", "Евро / иена"), _fx("GBPJPY", "Фунт / иена"),
    _fx("EURCHF", "Евро / франк"), _fx("AUDJPY", "Австралийский доллар / иена"),
    _fx("AUDNZD", "Австралийский / новозеландский доллар"), _fx("AUDCHF", "Австралийский доллар / франк"),
    Item("XAUUSD", "Золото", "metal", ("XAU", "USD"), ("GOLD",)),
    Item("XAGUSD", "Серебро", "metal", ("XAG", "USD"), ("SILVER",)),
    Item("BTCUSD", "Биткоин", "crypto", ("BTC", "USD"), ("BITCOIN",)),
    Item("ETHUSD", "Эфириум", "crypto", ("ETH", "USD"), ("ETHEREUM",)),
    Item("SOLUSD", "Солана", "crypto", ("SOL", "USD"), ("SOLANA",)),
    Item("US500", "Индекс S&P 500", "index", ("USD",), ("SPX500", "SP500", "US500CASH")),
    Item("US100", "Индекс Nasdaq 100", "index", ("USD",), ("NAS100", "USTEC", "USNDAQ100", "NDX100")),
    Item("SPY", "ETF на S&P 500", "stock", ("USD",)), Item("QQQ", "ETF на Nasdaq 100", "stock", ("USD",)),
    Item("AAPL", "Apple", "stock", ("USD",), ("APPLE",)), Item("MSFT", "Microsoft", "stock", ("USD",), ("MICROSOFT",)),
    Item("NVDA", "Nvidia", "stock", ("USD",), ("NVIDIA",)), Item("TSLA", "Tesla", "stock", ("USD",), ("TESLA",)),
    Item("AMZN", "Amazon", "stock", ("USD",), ("AMAZON",)),
]

FULL = 4  # SYMBOL_TRADE_MODE_FULL


def broker_symbols(b: Broker) -> list[dict]:
    """Brokerdagi hamma nomlar. Ko'prik orqali bitta so'rovda oddiy ro'yxat bo'lib keladi (tez)."""
    keys = ("name", "path", "description", "currency_base", "currency_profit", "trade_mode", "trade_calc_mode")
    if b.cfg.broker.backend == "mt5linux" and hasattr(b.mt5, "eval"):
        rows = b.mt5.eval(f"[tuple(getattr(s, k) for k in {keys!r}) for s in (mt5.symbols_get() or ())]")
    else:
        rows = [tuple(getattr(s, k) for k in keys) for s in (b.mt5.symbols_get() or ())]
    if not rows:
        raise BrokerError("брокер не вернул список инструментов")
    return [dict(zip(keys, r)) for r in rows]


def kind_of(s: dict) -> str:
    base, text = str(s["currency_base"]).upper(), f"{s['path']} {s['description']}".lower()
    if base in ("XAU", "XAG", "XPT", "XPD"):
        return "metal"
    for kind, words in (("crypto", ("crypto", "bitcoin", "крипто")), ("metal", ("metal", "gold", "silver", "металл")),
                        ("energy", ("energ", "crude", "brent", "natural gas", "нефть")),
                        ("index", ("indices", "index", "индекс")),
                        ("stock", ("stock", "share", "equit", "etf", "акци"))):
        if any(w in text for w in words):
            return kind
    return "forex" if s["trade_calc_mode"] in (0, 5) else "other"


def currencies_of(s: dict, kind: str) -> list[str]:
    base, profit = str(s["currency_base"]).upper(), str(s["currency_profit"]).upper()
    pair = kind in ("forex", "metal", "crypto") and base and base != profit
    return [c for c in ((base, profit) if pair else (profit,)) if c]


def _score(item: Item, s: dict) -> tuple | None:
    """Nom mosligi: kichik = yaxshi, None = mos emas. Broker qo'shimchalari: EURUSD.m, #AAPL, AAPL.US."""
    if s["trade_mode"] != FULL:
        return None
    name = s["name"].upper()
    loose = r"[A-Z]{0,3}" if item.kind == "forex" else ""  # EURUSDM; aksiyada bunday bo'lsa boshqa kompaniya
    for rank, code in enumerate((item.code, *item.aliases)):
        if name == code:
            return rank, 0, len(name)
        if re.fullmatch(rf"[#.]?{re.escape(code)}(?:{loose}|[._\-#+!][A-Z0-9._\-]*|[#+!])", name):
            if item.kind == "forex" and s["currency_base"] and (
                    (s["currency_base"].upper(), s["currency_profit"].upper()) != item.currencies):
                continue
            return rank, 1, len(name)
    return None


def match(item: Item, symbols: list[dict]) -> str | None:
    hits = sorted((sc, s["name"]) for s in symbols if (sc := _score(item, s)) is not None)
    return hits[0][1] if hits else None


def catalog(symbols: list[dict]) -> list[dict]:
    return [{"code": i.code, "title": i.title, "kind": i.kind, "currencies": list(i.currencies),
             "starter": i.starter, "name": match(i, symbols)} for i in CATALOG]


def search(symbols: list[dict], q: str, limit: int = 40) -> list[dict]:
    q = q.strip().lower()
    hit = [s for s in symbols if s["trade_mode"] == FULL and (q in s["name"].lower() or q in s["description"].lower())]
    hit.sort(key=lambda s: (not s["name"].lower().lstrip("#.").startswith(q), len(s["name"]), s["name"]))
    return [{"name": s["name"], "title": s["description"], "kind": (k := kind_of(s)),
             "currencies": currencies_of(s, k)} for s in hit[:limit]]


def capital(cfg: Config, equity: float) -> float:
    return min(cfg.risk.capital_cap, equity)


def inspect(b: Broker, cfg: Config, name: str, equity: float) -> dict:
    """Instrument savdoga yaroqlimi: odatiy stop zarari, kerakli kapital, spred."""
    try:
        i, t, f = b.info(name), b.tick(name), features(b.bars(name), cfg.strategy_params)
        d = 1.5 * float(f.atr.iloc[-1])
        loss = b.loss(name, "buy", i.volume_min, t.ask, t.ask - d)
        need, spread = loss / (cfg.risk.risk_per_trade_pct / 100), 100 * (t.ask - t.bid) / d
        problem = ("history" if len(f) < MIN_BARS else "capital" if need > capital(cfg, equity) else
                   "spread" if spread > cfg.risk.max_spread_to_stop_pct else "")
        return {"name": name, "min_lot": float(i.volume_min), "loss": round(float(loss), 2), "need": round(float(need)),
                "spread_pct": round(float(spread), 1), "problem": problem, "error": ""}
    except (BrokerError, ZeroDivisionError, ValueError) as e:
        return {"name": name, "problem": "error", "error": str(e)[:160]}


PROBLEM = {"": "подходит", "capital": "не хватает капитала", "spread": "большой спред сейчас",
           "history": "мало истории", "error": "ошибка"}


def as_cfg(row: dict) -> SymbolCfg:
    return SymbolCfg(name=row["name"], currencies=row["currencies"], kind=row["kind"])
