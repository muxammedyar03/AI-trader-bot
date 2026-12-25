import math
import random

import pytest

from trader.config import RiskCfg
from trader.risk import Account, OpenPos, Ticket, check

CFG = RiskCfg(capital_cap=200)


def acc(**k):
    return Account(**{**dict(equity=200.0, day_start_equity=200.0, peak_equity=200.0, trades_today=0), **k})


def tk(**k):
    d = dict(symbol="EURUSD", side="buy", entry=1.1, stop=1.0985, target=1.103, rr=2.0, spread=0.0001,
             loss_per_lot=150.0, margin_per_lot=220.0, vol_min=0.01, vol_step=0.01, vol_max=100,
             currencies=("EUR", "USD"))
    return Ticket(**{**d, **k})


def pos(**k):
    return OpenPos(**{**dict(ticket=1, symbol="GBPUSD", side="sell", volume=.01, entry=1.3, sl=1.31, tp=1.28,
                             profit=0, risk_money=1.5, currencies=("GBP", "USD")), **k})


def test_ok():
    v = check(CFG, acc(), tk())
    assert v.ok and v.volume == 0.01 and v.risk_money == pytest.approx(1.5)


@pytest.mark.parametrize("a,t,word", [
    (acc(halted="daily"), tk(), "остановлена"),
    (acc(equity=196.0), tk(), "daily"),
    (acc(equity=100.0, day_start_equity=100.0, peak_equity=125.0), tk(), "drawdown"),
    (acc(trades_today=3), tk(), "лимит сделок"),
    (acc(positions=[pos(), pos(ticket=2, symbol="AUDUSD")]), tk(), "лимит открытых"),
    (acc(positions=[pos(symbol="EURUSD")]), tk(), "уже есть позиция"),
    (acc(positions=[pos(side="buy")]), tk(), "USD"),
    (acc(positions=[pos(risk_money=math.inf)]), tk(), "уже занят"),
    (acc(), tk(stop=1.101), "стороны"),
    (acc(), tk(rr=1.5), "прибыль/риск"),
    (acc(), tk(spread=0.0005), "спред"),
    (acc(), tk(loss_per_lot=400.0), "минимального лота"),
    (acc(), tk(loss_per_lot=float("nan")), "неполные"),
    (acc(), tk(margin_per_lot=20000.0), "маржа"),
    (acc(equity=197.5), tk(positions=None) if False else tk(loss_per_lot=190.0), "минимального лота"),
])
def test_rejects(a, t, word):
    v = check(CFG, a, t)
    assert not v.ok and word in v.reason, v.reason


def test_never_exceeds_limits_fuzz():
    rnd, passed = random.Random(0), 0
    for _ in range(20000):
        eq0 = rnd.uniform(50, 5000)
        a = acc(day_start_equity=eq0, peak_equity=eq0, equity=eq0 - rnd.uniform(0, 5),
                positions=[pos(risk_money=rnd.uniform(0, 3))] if rnd.random() < .5 else [])
        cfg = RiskCfg(capital_cap=rnd.uniform(100, 3000))
        v = check(cfg, a, tk(loss_per_lot=rnd.uniform(1, 600)))
        if v.ok:
            passed += 1
            cap0, cap = min(cfg.capital_cap, eq0), min(cfg.capital_cap, a.equity)
            assert v.risk_money <= cap * .01 + 1e-6
            assert eq0 - a.equity + sum(p.risk_money for p in a.positions) + v.risk_money <= cap0 * .02 + 1e-6
    assert passed > 1000
