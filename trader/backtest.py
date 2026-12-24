"""Qoidalarni tarixda sinash. Claude filtri kirmaydi: model o'tmishni bilishi mumkin,
shuning uchun uni tarixda sinash aldamchi yaxshi natija beradi."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config
from .strategies import features, resolve, signals


def run(df: pd.DataFrame, symbol: str, cfg: Config, spread: float) -> pd.DataFrame:
    f = features(df)
    o, h, l, c = (f[k].to_numpy() for k in ("open", "high", "low", "close"))
    closes = (pd.DatetimeIndex(f.closed_at) - pd.Timedelta(hours=cfg.broker.server_utc_offset)).hour
    hours = {int(t.split(":")[0]) for t in cfg.schedule_utc}
    hold, rows, i, n = pd.Timedelta(days=cfg.risk.max_hold_days), [], 200, len(f)
    while i < n - 1:
        if closes[i] not in hours:
            i += 1
            continue
        nxt = i + 1
        for s in signals(f, i, symbol, cfg.strategies):
            buy = s.side == "buy"
            entry = o[i + 1] + (spread if buy else 0.0)  # shamlar bid narxida
            risk, tp, rr = resolve(s, entry, cfg.risk.min_rr)
            if (risk <= 0 or rr < cfg.risk.min_rr - 1e-6 or abs(entry - s.close) > 0.3 * abs(s.close - s.stop)
                    or spread / risk * 100 > cfg.risk.max_spread_to_stop_pct):
                continue
            t0, px, j = f.time[i + 1], None, i + 1
            adj = 0.0 if buy else spread                  # sell ask narxida yopiladi
            for j in range(i + 1, n):
                op, hi, lo = o[j] + adj, h[j] + adj, l[j] + adj
                if (lo <= s.stop) if buy else (hi >= s.stop):       # bir shamda ikkalasi bo'lsa: stop
                    px = min(op, s.stop) if buy else max(op, s.stop)  # gep bo'lsa ochilish narxi
                elif (hi >= tp) if buy else (lo <= tp):
                    px = tp
                elif f.time[j] - t0 >= hold:
                    px = c[j] + adj
                if px is not None:
                    break
            if px is None:
                break  # tarix tugadi
            rows.append((t0, f.time[j], symbol, s.strategy, s.side, (px - entry) * (1 if buy else -1) / risk))
            nxt = j + 1
            break
        i = nxt
    return pd.DataFrame(rows, columns=["opened", "closed", "symbol", "strategy", "side", "r"])


def stats(t: pd.DataFrame) -> dict:
    if t.empty:
        return {"bitim": 0}
    r = t.sort_values("closed").r.to_numpy()
    eq = np.concatenate([[0], r.cumsum()])
    loss = -r[r < 0].sum()
    se = r.std(ddof=1) / np.sqrt(len(r)) if len(r) > 1 else float("nan")
    return {"bitim": len(r), "yutuq_%": round(100 * (r > 0).mean(), 1), "o'rtacha_R": round(r.mean(), 3),
            "xato_±R": round(1.96 * se, 3), "PF": round(r[r > 0].sum() / loss, 2) if loss else float("inf"),
            "max_tushish_R": round((np.maximum.accumulate(eq) - eq).max(), 1)}


def report(t: pd.DataFrame) -> str:
    if t.empty:
        return "Bitim yo'q."
    cut = t.opened.min() + (t.opened.max() - t.opened.min()) * 0.7
    groups = {"HAMMASI": t, "birinchi 70%": t[t.opened <= cut], "oxirgi 30%": t[t.opened > cut],
              **{f"  {k}": g for k, g in t.groupby("strategy")}, **{f"  {k}": g for k, g in t.groupby("symbol")}}
    s = stats(t)
    lo = s["o'rtacha_R"] - s["xato_±R"] if s["bitim"] > 1 else float("nan")
    verdict = ("Ustunlik statistik ko'rinadi, demo bilan tasdiqlang." if lo > 0 else
               "Ustunlik ISBOTLANMAGAN: o'rtacha natija noldan ishonchli yuqori emas. Real pulga o'tmang.")
    return (pd.DataFrame({k: stats(g) for k, g in groups.items()}).T.to_string() +
            f"\n\n{verdict}\nSvop va sirpanish hisobga olinmagan, real natija bundan yomonroq bo'ladi.")
