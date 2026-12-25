from types import SimpleNamespace as NS

import pytest
from conftest import FakeMT5, make_bars

from trader import engine as E
from trader.brain import Brain, EntryDecision, ManageDecision, Review
from trader.broker import Broker, BrokerError
from trader.news import News
from trader.strategies import features, signals

BUY = {"trend_pullback": True, "range_reversal": False, "breakout": False}


def bars_with_signal():
    df = make_bars(3000, seed=3, drift=0.00004)
    f = features(df)
    for i in range(len(df) - 1, 1000, -1):
        s = signals(f, i, "EURUSD", BUY)
        if s and s[0].side == "buy" and s[0].close - s[0].stop < 0.0019:
            return df.iloc[: i + 1]
    raise AssertionError




class FakeClient:
    def __init__(self, verdict="approve", action="hold", stop="end_turn", boom=False, cid=None):
        self.v, self.a, self.s, self.boom, self.cid, self.calls = verdict, action, stop, boom, cid, 0
        self.messages = self

    def parse(self, output_format, messages, **k):
        import json
        self.calls += 1
        if self.boom:
            raise TimeoutError
        d = json.loads(messages[0]["content"])
        if output_format is EntryDecision:
            out = EntryDecision(reviews=[Review(candidate_id=self.cid or c["candidate_id"], regime="healthy_trend",
                                                verdict=self.v, main_risk="x", reason="y") for c in d["candidates"]])
        else:
            out = ManageDecision(action=self.a, thesis_intact=True, reason="z")
        return NS(stop_reason=self.s, parsed_output=out, usage=NS(input_tokens=1, output_tokens=1))


def build(cfg, store, client=None, equity=200.0, demo=True, news="[]"):
    cfg.strategies = BUY
    mt = FakeMT5(bars_with_signal(), equity, demo)
    client = client or FakeClient()
    n = News(cfg.news, lambda: news)
    if news == "[]":
        n.cfg = cfg.news.model_copy(update={"enabled": False})
    msgs = []
    return E.Engine(cfg, Broker(cfg, mt), store, Brain(cfg.claude, store, client), n, msgs.append), mt, client, msgs


def test_opens_with_stop_and_target(cfg, store):
    e, mt, _, _ = build(cfg, store)
    e.cycle()
    r = mt.sent[0]
    assert len(mt.sent) == 1 and r["sl"] < r["price"] < r["tp"] and r["volume"] == 0.01
    assert store.rows("SELECT * FROM trades")[0]["risk"] <= 2.0
    e.cycle()
    assert len(mt.sent) == 1  # ikkinchi marta ochmaydi


@pytest.mark.parametrize("client", [FakeClient("skip"), FakeClient(boom=True), FakeClient(stop="max_tokens"),
                                    FakeClient(stop="refusal"), FakeClient(cid="EURUSD:fake:buy")])
def test_claude_failure_means_no_trade(cfg, store, client):
    e, mt, _, _ = build(cfg, store, client)
    e.cycle()
    assert client.calls == 1 and not mt.sent


def test_small_capital_never_reaches_claude(cfg, store):
    e, mt, c, _ = build(cfg, store, equity=60.0)
    e.cycle()
    assert not mt.sent and c.calls == 0
    assert "минимального лота" in store.rows("SELECT data FROM log WHERE kind='candidate'")[0]["data"]


def test_demo_config_refuses_real_account(cfg, store):
    e, mt, _, _ = build(cfg, store, demo=False)
    e.cycle()
    assert not mt.sent


def test_live_gate(cfg, store, monkeypatch):
    cfg.mode = "live"
    e, mt, _, _ = build(cfg, store, demo=False)
    e.cycle()
    assert not mt.sent and len(E.live_blockers(cfg, store, 777)) == 3
    monkeypatch.setenv("LIVE_CONFIRM_ACCOUNT", "777")
    assert len(E.live_blockers(cfg, store, 777)) == 2


def test_stop_file(cfg, store):
    e, mt, c, _ = build(cfg, store)
    E.STOP_FILE.write_text("x")
    e.cycle()
    assert not mt.sent and c.calls == 0


def test_news_missing_or_near_blocks(cfg, store):
    e, mt, c, _ = build(cfg, store, news="buzuq")
    e.cycle()
    assert not mt.sent and c.calls == 0
    from datetime import datetime, timedelta, timezone
    import json
    ev = json.dumps([{"date": (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(), "country": "USD",
                      "title": "CPI", "impact": "High"}])
    n = News(cfg.news, lambda: ev)
    assert "CPI" in n.blocked(["USD"]) and not n.blocked(["JPY"])


def test_daily_limit_flattens_and_halts(cfg, store):
    e, mt, _, msgs = build(cfg, store)
    e.cycle()
    mt.equity = 195.9
    e.guard()
    assert not mt.pos and store.get("halted") == "daily"
    e.cycle()
    assert len(mt.sent) == 2
    assert store.rows("SELECT profit FROM trades")[0]["profit"] == -1.0
    n = len(msgs)
    e.guard()
    assert len(msgs) == n  # xabar takrorlanmaydi


def test_missing_stop_closes_position(cfg, store):
    e, mt, _, msgs = build(cfg, store)
    mt.drop_sl = True
    e.cycle()
    assert not mt.pos and any("стоп не установлен" in m for m in msgs)


def test_lost_reply_not_resent(cfg, store):
    e, mt, _, msgs = build(cfg, store)
    mt.lose_reply = True
    e.cycle()
    assert len(mt.sent) == 1 and store.get("trades_today") == 1
    e.cycle()
    assert len(mt.sent) == 1
    assert store.rows("SELECT strategy FROM trades")[0]["strategy"] == "восстановлена"


def test_breakeven_only_after_1r_and_never_widens(cfg, store):
    c = FakeClient(action="breakeven")
    e, mt, _, _ = build(cfg, store, c)
    e.cycle()
    p, sl0 = mt.pos[0], mt.pos[0].sl
    e.cycle()
    assert p.sl == sl0
    p.profit, mt.bid = 5.0, p.price_open + 0.005
    e.cycle()
    assert p.sl == pytest.approx(p.price_open, abs=1e-5) and p.sl > sl0
    n = len(mt.sent)
    e.cycle()
    assert len(mt.sent) == n


def test_foreign_positions_untouched(cfg, store):
    e, mt, _, _ = build(cfg, store)
    mt.pos.append(NS(magic=0, ticket=99, symbol="EURUSD", type=0, volume=1, sl=0, tp=0))
    assert e.b.positions() == []
    e.flatten("test")
    assert len(mt.pos) == 1


def test_schedule_once_per_slot(cfg, store):
    from datetime import datetime, timezone
    e, *_ = build(cfg, store)
    t = datetime(2026, 12, 24, 7, 5, tzinfo=timezone.utc)
    k = e.due(t)
    assert k.endswith("07:02")
    store.set("last_slot", k)
    assert not e.due(t) and not e.due(t.replace(minute=30))


def test_call_budget(cfg, store):
    cfg.claude.max_calls_per_day = 1
    store.set("calls_today", 0)
    assert store.take_claude_call(1) and not store.take_claude_call(1)
