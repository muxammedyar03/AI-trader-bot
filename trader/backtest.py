"""Qoidalarni tarixda sinash. Claude filtri kirmaydi: model o'tmishni bilishi mumkin,
shuning uchun uni tarixda sinash aldamchi yaxshi natija beradi."""
from __future__ import annotations

from statistics import NormalDist

import numpy as np
import pandas as pd

from .config import Config
from .strategies import build, features, resolve, setups

COLS = ["opened", "closed", "symbol", "strategy", "side", "r"]
MIN_TRADES = 50


class Cancelled(Exception):
    pass


def run(df: pd.DataFrame, symbol: str, cfg: Config, spread: float, since=None, tick=lambda share: None) -> pd.DataFrame:
    p = cfg.strategy_params
    f = features(df, p)
    m = setups(f, p)
    m = m[[k for k in m.columns if cfg.strategies.get(k.split(":")[0])]]
    o, h, l, c = (f[k].to_numpy() for k in ("open", "high", "low", "close"))
    hour = (pd.DatetimeIndex(f.closed_at) - pd.Timedelta(hours=cfg.broker.server_utc_offset)).hour
    ok = m.any(axis=1).to_numpy() & np.isin(hour, [int(t.split(":")[0]) for t in cfg.schedule_utc])
    ok[:200] = False
    if since is not None:
        ok &= (f.time >= since).to_numpy()
    hold, rows, n, free = pd.Timedelta(days=cfg.risk.max_hold_days), [], len(f), 0
    times, todo = f.time, np.flatnonzero(ok)
    for q, i in enumerate(todo):
        if q % 200 == 0:
            tick(q / len(todo))
        if i < free or i >= n - 1:
            continue
        row, flags = f.iloc[i], m.iloc[i]
        for key in m.columns[flags.to_numpy()]:
            s = build(row, symbol, key, p)
            buy = s.side == "buy"
            entry = o[i + 1] + (spread if buy else 0.0)  # shamlar bid narxida
            risk, tp, rr = resolve(s, entry, cfg.risk.min_rr)
            if (risk <= 0 or rr < cfg.risk.min_rr - 1e-6 or abs(entry - s.close) > 0.3 * abs(s.close - s.stop)
                    or spread / risk * 100 > cfg.risk.max_spread_to_stop_pct):
                continue
            t0, px, j = times[i + 1], None, i + 1
            adj = 0.0 if buy else spread                  # sell ask narxida yopiladi
            for j in range(i + 1, n):
                op, hi, lo = o[j] + adj, h[j] + adj, l[j] + adj
                if (lo <= s.stop) if buy else (hi >= s.stop):       # bir shamda ikkalasi bo'lsa: stop
                    px = min(op, s.stop) if buy else max(op, s.stop)  # gep bo'lsa ochilish narxi
                elif (hi >= tp) if buy else (lo <= tp):
                    px = tp
                elif times[j] - t0 >= hold:
                    px = c[j] + adj
                if px is not None:
                    break
            if px is None:
                free = n  # tarix tugadi
                break
            rows.append((t0, times[j], symbol, s.strategy, s.side, (px - entry) * (1 if buy else -1) / risk))
            free = j + 1
            break
    return pd.DataFrame(rows, columns=COLS)


def stats(t: pd.DataFrame) -> dict:
    if t.empty:
        return {"n": 0, "win_rate": None, "avg_r": None, "sum_r": 0.0, "pf": None, "dd_r": 0.0}
    r = t.sort_values("closed").r.to_numpy()
    eq, loss = np.concatenate([[0], r.cumsum()]), -r[r < 0].sum()
    return {"n": len(r), "win_rate": round(float(100 * (r > 0).mean()), 1), "avg_r": round(float(r.mean()), 3),
            "sum_r": round(float(r.sum()), 1), "pf": round(float(r[r > 0].sum() / loss), 2) if loss else None,
            "dd_r": round(float((np.maximum.accumulate(eq) - eq).max()), 1)}


def interval(t: pd.DataFrame, trials: int = 1) -> tuple[float, float]:
    """O'rtacha R uchun 95% oraliq. Bir haftadagi bitimlar bog'liq (juftliklar birga yuradi), shuning uchun
    xato haftalar bo'yicha hisoblanadi. Qancha ko'p variant sinalsa, talab shuncha qattiq (Bonferroni)."""
    w = t.r - t.r.mean()
    g = w.groupby(pd.DatetimeIndex(t.opened).to_period("W").astype(str).to_numpy()).sum()
    if len(g) < 2:
        return float("-inf"), float("inf")
    se = float(np.sqrt((g**2).sum() * len(g) / (len(g) - 1)) / len(t))
    z = NormalDist().inv_cdf(1 - 0.025 / max(1, trials))
    return float(t.r.mean() - z * se), float(t.r.mean() + z * se)


def analyze(t: pd.DataFrame, trials: int = 1) -> dict:
    t = t.sort_values("closed").reset_index(drop=True)
    out = {"all": stats(t), "trials": trials, "early": stats(t), "late": stats(t), "by_strategy": [], "by_symbol": [],
           "equity": [], "low": None, "high": None}
    if len(t):
        cut = t.opened.min() + (t.opened.max() - t.opened.min()) * 0.7
        out["early"], out["late"] = stats(t[t.opened <= cut]), stats(t[t.opened > cut])
        for k in ("strategy", "symbol"):
            out[f"by_{k}"] = [{"name": n, **stats(g)} for n, g in t.groupby(k)]
        lo, hi = interval(t, trials)
        out["low"], out["high"] = (round(v, 3) if np.isfinite(v) else None for v in (lo, hi))
        eq = t.r.cumsum()
        keep = np.unique(np.linspace(0, len(t) - 1, min(len(t), 400)).astype(int))
        out["equity"] = [[t.closed[i].isoformat(), round(float(eq[i]), 2)] for i in keep]
    if len(t) < MIN_TRADES or out["low"] is None:
        v = "few"
    elif out["low"] > 0 and (out["late"]["avg_r"] or 0) > 0:
        v = "positive"
    elif out["high"] < 0:
        v = "negative"
    else:
        v = "unproven"
    out["verdict"] = v
    return out


VERDICT = {
    "few": f"Слишком мало сделок (нужно хотя бы {MIN_TRADES}): выводов делать нельзя.",
    "positive": "Преимущество на истории видно. Подтвердите его на демо-счёте: прошлое не гарантирует будущее.",
    "unproven": "Преимущество НЕ доказано: результат неотличим от случайного. На реальные деньги переходить нельзя.",
    "negative": "Настройки стабильно убыточны на истории.",
}


def report(t: pd.DataFrame, trials: int = 1) -> str:
    if t.empty:
        return "Сделок нет."
    a = analyze(t, trials)
    rows = {"ВСЕ": a["all"], "первые 70%": a["early"], "последние 30%": a["late"],
            **{f"  {x['name']}": x for x in a["by_strategy"] + a["by_symbol"]}}
    tab = pd.DataFrame({k: {"сделок": v["n"], "прибыльных %": v["win_rate"], "средний R": v["avg_r"], "PF": v["pf"],
                            "просадка R": v["dd_r"]} for k, v in rows.items()}).T
    return (f"{tab.to_string()}\n\nСредний R с 95% точностью: от {a['low']} до {a['high']}\n{VERDICT[a['verdict']]}\n"
            "Своп, проскальзывание и фильтр Claude не учтены: реальный результат будет другим, скорее хуже.")
