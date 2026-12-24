"""Strategiya qoidalari. Live va backtest AYNAN shu kodni ishlatadi.

Kirish: yopilgan H1 shamlar. H4 trend H1'dan yig'iladi va faqat to'liq yopilgan
H4 shamlar ko'rinadi, ya'ni kelajakdagi ma'lumot aralashmaydi.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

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


def features(df: pd.DataFrame) -> pd.DataFrame:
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

    f["hi24"], f["lo24"] = f.high.shift().rolling(24).max(), f.low.shift().rolling(24).min()
    f["hi48"], f["lo48"] = f.high.shift().rolling(48).max(), f.low.shift().rolling(48).min()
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


def signals(f: pd.DataFrame, i: int, symbol: str, enabled: dict[str, bool]) -> list[Candidate]:
    if i < 3:
        return []
    r, a = f.iloc[i], f.iloc[i].atr
    if not np.isfinite([a, r.atr_slow, r.adx, r.rsi, r.hi48, r.e200]).all() or a <= 0:
        return []
    out: list[Candidate] = []

    def add(name: str, side: str, stop: float, target: float | None = None) -> None:
        # Stop 1..2.5 ATR oralig'ida: juda yaqin stop shovqinga ilinadi
        s = 1 if side == "buy" else -1
        dist = float(np.clip((r.close - stop) * s, a, 2.5 * a))
        out.append(Candidate(symbol, name, side, float(r.close), float(r.close - s * dist),
                             None if target is None else float(target), float(a)))

    recent = f.iloc[i - 2 : i + 1]
    if enabled.get("trend_pullback") and r.adx > 18:
        if r.trend == 1 and (recent.low <= recent.ema20).any() and r.close > r.ema20 and r.close > r.open:
            add("trend_pullback", "buy", r.lo5 - 0.2 * a)
        if r.trend == -1 and (recent.high >= recent.ema20).any() and r.close < r.ema20 and r.close < r.open:
            add("trend_pullback", "sell", r.hi5 + 0.2 * a)

    if enabled.get("range_reversal") and r.adx < 20:
        w = r.hi48 - r.lo48
        if w > 4 * a:
            if r.low <= r.lo48 + 0.15 * w and r.close > r.lo48 and r.close > r.open and r.rsi < 45:
                add("range_reversal", "buy", min(r.lo48, r.low) - 0.3 * a, r.hi48 - 0.1 * w)
            if r.high >= r.hi48 - 0.15 * w and r.close < r.hi48 and r.close < r.open and r.rsi > 55:
                add("range_reversal", "sell", max(r.hi48, r.high) + 0.3 * a, r.lo48 + 0.1 * w)

    if enabled.get("breakout") and (r.high - r.low) > 1.2 * a and a > r.atr_slow:
        if r.close > r.hi24 and r.trend >= 0:
            add("breakout", "buy", r.close - 1.5 * a)
        if r.close < r.lo24 and r.trend <= 0:
            add("breakout", "sell", r.close + 1.5 * a)
    return out


def resolve(c: Candidate, entry: float, rr: float) -> tuple[float, float, float]:
    """Haqiqiy kirish narxi uchun (risk masofasi, maqsad, R/R)."""
    s = 1 if c.side == "buy" else -1
    risk = (entry - c.stop) * s
    if risk <= 0:
        return risk, entry, 0.0
    target = c.target if c.target is not None else entry + s * rr * risk
    return risk, target, (target - entry) * s / risk
