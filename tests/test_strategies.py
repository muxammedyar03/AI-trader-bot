import numpy as np
import pandas as pd
from conftest import make_bars

from trader import backtest
from trader.strategies import features, resolve, signals

ALL = {"trend_pullback": True, "range_reversal": True, "breakout": True}


def test_no_lookahead():
    """Tarixni i-shamda kesish i-shamdagi signalni o'zgartirmasligi kerak."""
    df, hits = make_bars(2500, drift=0.00002), 0
    full = features(df)
    for i in range(1200, 2500, 7):
        a, b = signals(full, i, "X", ALL), signals(features(df.iloc[: i + 1]), i, "X", ALL)
        assert a == b
        hits += len(a)
    assert hits > 5


def test_every_strategy_fires_with_valid_stop():
    seen = set()
    for seed in range(6):
        f = features(make_bars(3000, seed=seed))
        for i in range(1000, 3000):
            for c in signals(f, i, "X", ALL):
                s = 1 if c.side == "buy" else -1
                assert c.atr * .999 <= (c.close - c.stop) * s <= 2.5 * c.atr * 1.001
                risk, tp, rr = resolve(c, c.close, 2)
                assert risk > 0 and (c.target is not None or abs(rr - 2) < 1e-9)
                seen.add((c.strategy, c.side))
    assert len(seen) == 6


def test_backtest_random_walk_has_no_edge(cfg):
    """Tasodifiy bozorda foyda chiqsa, backtestda xato bor."""
    cfg.schedule_utc = [f"{h:02d}:02" for h in range(24)]
    t = pd.concat(backtest.run(make_bars(12000, seed=s), "X", cfg, 0.0) for s in range(6))
    se = t.r.std() / np.sqrt(len(t))
    assert len(t) > 500 and abs(t.r.mean()) < 3 * se
    cost = pd.concat(backtest.run(make_bars(12000, seed=s), "X", cfg, 0.00012) for s in range(6))
    assert cost.r.mean() < t.r.mean()
    assert "ISBOTLANMAGAN" in backtest.report(cost)
