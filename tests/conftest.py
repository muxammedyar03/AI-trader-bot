import os
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from trader import config, engine, notify  # noqa: E402
from trader.store import Store  # noqa: E402


def make_bars(n=3000, seed=1, start=1.10, vol=0.0008, drift=0.0):
    rng = np.random.default_rng(seed)
    c = start + np.cumsum(rng.normal(drift, vol, n))
    o = np.concatenate([[start], c[:-1]])
    w = np.abs(rng.normal(0, vol / 2, (2, n)))
    t = pd.date_range("2025-01-06", periods=n, freq="h")
    return pd.DataFrame({"time": t, "open": o, "high": np.maximum(o, c) + w[0], "low": np.minimum(o, c) - w[1], "close": c})


class FakeMT5:
    """MT5 moduli taqlidi: EURUSD, 1 lot = 100 000."""
    TIMEFRAME_H1, ORDER_TYPE_BUY, ORDER_TYPE_SELL = 16385, 0, 1
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2
    TRADE_ACTION_DEAL, TRADE_ACTION_SLTP, ORDER_TIME_GTC = 1, 6, 0
    TRADE_RETCODE_DONE, TRADE_RETCODE_DONE_PARTIAL = 10009, 10010

    def __init__(self, bars, equity=200.0, demo=True):
        self.bars, self.equity, self.demo = bars, equity, demo
        self.bid, self.spread, self.now = float(bars.close.iloc[-1]), 0.0001, 1_800_000_000
        self.pos, self.deals, self.sent, self.drop_sl, self.lose_reply = [], {}, [], False, False

    def last_error(self): return (-1, "fake")
    def account_info(self):
        return NS(login=777, trade_mode=0 if self.demo else 2, equity=self.equity, trade_allowed=True,
                  trade_expert=True, server="Fake", currency="USD")
    def terminal_info(self): return NS(connected=True, trade_allowed=True)
    def symbols_get(self):
        fx = [(n, n[:3], n[3:6], 0, "Forex") for n in ("EURUSD.m", "GBPUSD.m", "USDJPY.m", "AUDUSD.m", "USDCAD.m",
                                                       "USDCHF.m", "NZDUSD.m", "EURJPY.m")]
        rest = [("GOLD", "USD", "USD", 2, "Metals"), ("#AAPL", "USD", "USD", 2, "Stocks"), ("METALS_X", "USD", "USD", 2, "Other"),
                ("SOLANA", "USD", "USD", 2, "Crypto"), ("#TSLA", "USD", "USD", 2, "Stocks")]
        off = [NS(name="EURUSD", path="Forex", description="", currency_base="EUR", currency_profit="USD", trade_mode=0,
                  trade_calc_mode=0)]
        return tuple(NS(name=n, path=p, description=f"{n} {p}", currency_base=b, currency_profit=q, trade_mode=4,
                        trade_calc_mode=c) for n, b, q, c, p in fx + rest) + tuple(off)
    def shutdown(self): self.closed = True
    def symbol_info(self, s):
        return NS(visible=True, digits=5, point=1e-5, volume_min=0.01, volume_step=0.01, volume_max=100.0,
                  filling_mode=2, trade_stops_level=10, spread=10)
    def symbol_info_tick(self, s): return NS(bid=self.bid, ask=self.bid + self.spread, time=self.now)
    def copy_rates_from_pos(self, s, tf, start, n):
        d = self.bars.tail(n).copy()
        d["time"] = (d.time - pd.Timestamp(0)) // pd.Timedelta(seconds=1)
        return d.to_records(index=False)
    def order_calc_profit(self, typ, s, v, a, b): return (b - a) * (1 if typ == 0 else -1) * v * 100_000
    def order_calc_margin(self, typ, s, v, p): return v * 100_000 * p / 500
    def positions_get(self, **k): return tuple(self.pos)
    def order_check(self, r): return NS(retcode=0, comment="")
    def order_send(self, r):
        assert eval(repr(r)) == r  # mt5linux so'rovni matn qilib yuboradi  # noqa: S307
        self.sent.append(r)
        if r["action"] == 6:
            next(p for p in self.pos if p.ticket == r["position"]).sl = r["sl"]
        elif "position" in r:
            p = next(p for p in self.pos if p.ticket == r["position"])
            self.pos.remove(p)
            self.deals[p.ticket] = [NS(entry=1, profit=-1.0, commission=0, swap=0, fee=0)]
        else:
            self.pos.append(NS(ticket=len(self.sent), symbol=r["symbol"], magic=r["magic"], type=r["type"],
                               volume=r["volume"], price_open=r["price"], price_current=r["price"],
                               sl=0.0 if self.drop_sl else r["sl"], tp=r["tp"], profit=0.0, swap=0.0, time=self.now))
        return None if self.lose_reply else NS(retcode=10009, comment="")
    def history_deals_get(self, position): return self.deals.get(position, [])


@pytest.fixture
def cfg():
    c = config.load()
    c.symbols = [config.SymbolCfg(name="EURUSD", currencies=["EUR", "USD"])]
    return c


@pytest.fixture
def store():
    s = Store(":memory:")
    return s


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "STOP_FILE", tmp_path / "STOP")
    monkeypatch.setattr(engine, "QUIT_FILE", tmp_path / "quit")
    monkeypatch.setattr(engine, "forex_open", lambda: True)
    monkeypatch.setattr(notify, "creds", lambda *a: (None, None))  # testlar hech qachon haqiqiy xabar yubormaydi
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "LIVE_CONFIRM_ACCOUNT"):
        monkeypatch.delenv(k, raising=False)
