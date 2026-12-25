"""Strategiya qoidalari. Live va backtest AYNAN shu kodni ishlatadi.

Kirish: yopilgan H1 shamlar. H4 trend H1'dan yig'iladi va faqat to'liq yopilgan
H4 shamlar ko'rinadi, ya'ni kelajakdagi ma'lumot aralashmaydi.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .config import StrategyParams

DEFAULTS = StrategyParams()
NAMES = ("trend_pullback", "range_reversal", "breakout")
MIN_BARS = 900


@dataclass(frozen=True)
class Candidate:
    symbol: str
    strategy: str
    side: str              # "buy" | "sell"
    close: float           # signal shamining yopilishi
    stop: float
    target: float | None   # None: kirish narxidan 2R hisoblanadi
    atr: float

    @property
    def id(self) -> str:
        return f"{self.symbol}:{self.strategy}:{self.side}"

    def as_dict(self) -> dict:
        return {"id": self.id, **asdict(self)}


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def _wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def features(df: pd.DataFrame, p: StrategyParams = DEFAULTS) -> pd.DataFrame:
    """df: time (datetime64), open, high, low, close. Faqat yopilgan shamlar."""
    f = df[["time", "open", "high", "low", "close"]].reset_index(drop=True).copy()
    pc = f.close.shift()
    tr = pd.concat([f.high - f.low, (f.high - pc).abs(), (f.low - pc).abs()], axis=1).max(axis=1)
    f["atr"] = _wilder(tr, 14)
    f["atr_slow"] = f.atr.rolling(100).mean()
    f["ema20"] = _ema(f.close, 20)

    d = f.close.diff()
    up, dn = _wilder(d.clip(lower=0), 14), _wilder(-d.clip(upper=0), 14)
    f["rsi"] = 100 * up / (up + dn).replace(0, np.nan)

    hi, lo = f.high.diff(), -f.low.diff()
    pdm = hi.where((hi > lo) & (hi > 0), 0.0)
    ndm = lo.where((lo > hi) & (lo > 0), 0.0)
    pdi, ndi = _wilder(pdm, 14) / f.atr, _wilder(ndm, 14) / f.atr
    f["adx"] = _wilder(100 * (pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan), 14)

    for k, n in (("brk", p.breakout.bars), ("rng", p.range_reversal.bars)):
        f[f"{k}_hi"], f[f"{k}_lo"] = f.high.shift().rolling(n).max(), f.low.shift().rolling(n).min()
    f["hi5"], f["lo5"] = f.high.rolling(5).max(), f.low.rolling(5).min()

    h4 = f.set_index("time").close.resample("4h").last().dropna().to_frame("c4")
    h4["e50"], h4["e200"] = _ema(h4.c4, 50), _ema(h4.c4, 200)
    h4["known_at"] = h4.index + pd.Timedelta(hours=4)
    f["closed_at"] = f.time + pd.Timedelta(hours=1)
    f = pd.merge_asof(f, h4.reset_index(drop=True), left_on="closed_at", right_on="known_at")
    f["trend"] = np.select(
        [(f.e50 > f.e200) & (f.c4 > f.e50), (f.e50 < f.e200) & (f.c4 < f.e50)], [1, -1], 0
    )
    f.loc[f.e200.isna(), "trend"] = 0
    return f


def setups(f: pd.DataFrame, p: StrategyParams = DEFAULTS) -> pd.DataFrame:
    """Har sham uchun qaysi signal bor (6 ta ustun: strategiya:tomon). Qoidalar FAQAT shu yerda."""
    a, up, dn = f.atr, f.close > f.open, f.close < f.open
    valid = (np.isfinite(f[["atr", "atr_slow", "adx", "rsi", "rng_hi", "brk_hi", "e200"]]).all(axis=1)
             & (a > 0) & (f.index >= 3))
    t, r, b = p.trend_pullback, p.range_reversal, p.breakout

    def touched(s: pd.Series) -> pd.Series:
        return s.rolling(t.touch_bars, min_periods=1).max() > 0

    w, big = f.rng_hi - f.rng_lo, ((f.high - f.low) > b.bar_atr * a) & (a > f.atr_slow)
    edge, flat = r.edge_pct / 100 * w, (f.adx < r.adx_max) & (w > r.width_atr * a)
    return pd.DataFrame({
        "trend_pullback:buy": (f.adx > t.adx_min) & (f.trend == 1) & touched(f.low <= f.ema20) & (f.close > f.ema20) & up,
        "trend_pullback:sell": (f.adx > t.adx_min) & (f.trend == -1) & touched(f.high >= f.ema20) & (f.close < f.ema20) & dn,
        "range_reversal:buy": flat & (f.low <= f.rng_lo + edge) & (f.close > f.rng_lo) & up & (f.rsi < r.rsi),
        "range_reversal:sell": flat & (f.high >= f.rng_hi - edge) & (f.close < f.rng_hi) & dn & (f.rsi > 100 - r.rsi),
        "breakout:buy": big & (f.close > f.brk_hi) & (f.trend >= 0),
        "breakout:sell": big & (f.close < f.brk_lo) & (f.trend <= 0),
    }).astype(bool).mul(valid, axis=0)


def build(row, symbol: str, key: str, p: StrategyParams = DEFAULTS) -> Candidate:
    """Signal shamidan stop va maqsad. Stop 1..2.5 ATR oralig'ida: juda yaqin stop shovqinga ilinadi."""
    name, side = key.split(":")
    s, a, target = (1 if side == "buy" else -1), row.atr, None
    if name == "trend_pullback":
        stop = (row.lo5 if s > 0 else row.hi5) - s * p.trend_pullback.stop_buffer_atr * a
    elif name == "range_reversal":
        w = row.rng_hi - row.rng_lo
        far = min(row.rng_lo, row.low) if s > 0 else max(row.rng_hi, row.high)
        stop = far - s * p.range_reversal.stop_buffer_atr * a
        target = float(row.rng_hi - 0.1 * w if s > 0 else row.rng_lo + 0.1 * w)
    else:
        stop = row.close - s * p.breakout.stop_atr * a
    dist = float(np.clip((row.close - stop) * s, a, 2.5 * a))
    return Candidate(symbol, name, side, float(row.close), float(row.close - s * dist), target, float(a))


def signals(f: pd.DataFrame, i: int, symbol: str, enabled: dict[str, bool],
            p: StrategyParams = DEFAULTS) -> list[Candidate]:
    m = setups(f.iloc[max(0, i - p.trend_pullback.touch_bars): i + 1], p).iloc[-1]
    return [build(f.iloc[i], symbol, k, p) for k in m.index if m[k] and enabled.get(k.split(":")[0])]


def resolve(c: Candidate, entry: float, rr: float) -> tuple[float, float, float]:
    """Haqiqiy kirish narxi uchun (risk masofasi, maqsad, R/R)."""
    s = 1 if c.side == "buy" else -1
    risk = (entry - c.stop) * s
    if risk <= 0:
        return risk, entry, 0.0
    target = c.target if c.target is not None else entry + s * rr * risk
    return risk, target, (target - entry) * s / risk
