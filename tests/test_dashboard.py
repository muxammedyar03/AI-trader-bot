import http.client
import json
import os
import stat
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import FakeMT5, make_bars
from trader import config, control, engine, lock
from trader.dashboard import botproc, data, envfile, server
from trader.store import Store

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def trade(ticket, profit, days_ago=0, risk=2.0, symbol="EURUSD", strategy="breakout", closed=True):
    t = NOW - timedelta(days=days_ago)
    return {"ticket": ticket, "symbol": symbol, "strategy": strategy, "side": "buy", "volume": 0.01, "entry": 1.1,
            "sl": 1.09, "tp": 1.12, "risk": risk, "opened": (t - timedelta(hours=3)).isoformat(),
            "closed": t.isoformat() if closed else None, "profit": profit if closed else None, "mode": "demo"}


ROWS = [trade(1, 4.0, 0), trade(2, -2.0, 1), trade(3, 6.0, 5), trade(4, -2.0, 20), trade(5, 3.0, 40),
        trade(6, 0, 0, closed=False)]


def test_summarize_counts_only_closed():
    s = data.summarize(ROWS)
    assert s["n"] == 5 and s["wins"] == 3 and s["win_rate"] == 60.0
    assert s["net"] == 9.0 and s["profit_factor"] == 3.25
    assert s["avg_r"] == pytest.approx(0.9) and s["best"] == 6.0 and s["worst"] == -2.0


def test_summarize_empty_and_no_losses():
    assert data.summarize([])["win_rate"] is None
    assert data.summarize([trade(1, 5.0)])["profit_factor"] is None


def test_periods_windows():
    p = data.periods(ROWS, NOW)
    assert (p["today"]["n"], p["week"]["n"], p["month"]["n"], p["all"]["n"]) == (1, 3, 4, 5)
    assert p["week"]["net"] == 8.0


def test_buckets_and_breakdown():
    assert [b["profit"] for b in data.buckets(ROWS, "day")][-1] == 4.0
    months = data.buckets(ROWS, "month")
    assert [m["label"] for m in months] == ["2026-11", "2026-12"] and months[1]["n"] == 4
    rows = [trade(1, 5, strategy="a"), trade(2, -1, strategy="b"), trade(3, 2, strategy="a")]
    b = data.breakdown(rows, "strategy")
    assert [x["name"] for x in b] == ["a", "b"] and b[0]["net"] == 7


def test_open_and_recent():
    assert [t["ticket"] for t in data.open_trades(ROWS)] == [6]
    assert [t["ticket"] for t in data.recent_closed(ROWS)][:2] == [1, 2]


def test_next_check_rolls_to_tomorrow():
    assert data.next_check(["01:02", "14:00"], NOW) == NOW.replace(hour=14, minute=0)
    assert data.next_check(["01:02", "07:02"], NOW) == (NOW + timedelta(days=1)).replace(hour=1, minute=2)


def test_stats_without_database(tmp_path):
    assert data.open_ro(tmp_path / "none.db") is None
    s = data.stats(None, NOW)
    assert s["periods"]["all"]["n"] == 0 and s["open"] == []


def test_stats_reads_real_store(tmp_path):
    st = Store(tmp_path / "t.db")
    st.trade_opened(ticket=1, account=7, mode="demo", symbol="EURUSD", strategy="breakout", side="buy",
                    volume=0.01, entry=1.1, sl=1.09, tp=1.12, risk=2.0, reason="x")
    st.trade_closed(1, 3.5)
    c = data.open_ro(tmp_path / "t.db")
    assert data.stats(c, datetime.now(timezone.utc))["periods"]["all"]["net"] == 3.5
    with pytest.raises(Exception):
        c.execute("DELETE FROM trades")  # dashboard bazaga yozolmaydi


def test_probe_mt5_ok_and_not_ready(cfg):
    m = FakeMT5(make_bars())
    ok = data.probe_mt5(cfg, connect_fn=lambda c: m, reach_fn=lambda c: True)
    assert ok["state"] == "ok" and ok["demo"] is True and ok["login"] == 777

    m.terminal_info = lambda: type("T", (), {"connected": True, "trade_allowed": False})()
    bad = data.probe_mt5(cfg, connect_fn=lambda c: m, reach_fn=lambda c: True)
    assert bad["state"] == "not_ready" and "Алготрейдинг" in bad["message"]


def test_probe_mt5_errors(cfg):
    def boom(c):
        raise ConnectionRefusedError("yo'q")
    assert data.probe_mt5(cfg, connect_fn=boom, reach_fn=lambda c: True)["state"] == "error"
    never = data.probe_mt5(cfg, connect_fn=boom, reach_fn=lambda c: False)  # ko'prik yo'q: ulanishga urinilmaydi
    assert never["state"] == "bridge_down"
    cfg.broker.backend = "native"
    assert data.probe_mt5(cfg, running_fn=lambda: False)["state"] == "terminal_closed"


def test_mt5_probe_caches_and_never_blocks(cfg):
    gate, calls = threading.Event(), []

    def slow(c):
        calls.append(1)
        gate.wait(5)
        return {"state": "ok"}

    p = data.Mt5Probe(ttl=60, probe=slow)
    assert p.get(cfg)["state"] == "unknown"  # darhol javob, tekshiruv orqada
    assert p.get(cfg)["checking"] and len(calls) == 1  # ikkinchi oqim ochilmaydi
    gate.set()
    for _ in range(100):
        if p.get(cfg)["state"] == "ok":
            break
        threading.Event().wait(0.05)
    assert p.get(cfg)["state"] == "ok" and len(calls) == 1


# --- qulf, boshqaruv, yo'llar ---
def test_lock_is_exclusive(tmp_path):
    f = tmp_path / "lock"
    a = lock.acquire(f)
    assert a is not None and lock.acquire(f) is None and lock.is_held(f)
    lock.release(a)
    assert not lock.is_held(f)


def test_control_stop_resume(store):
    control.stop()
    assert engine.STOP_FILE.exists()
    store.set("halted", "drawdown")
    store.set("peak", 500)
    assert control.resume(store) == ""
    assert not engine.STOP_FILE.exists() and store.get("halted") == "" and store.get("peak") == 0


def test_resume_keeps_daily_halt(store):
    store.set("halted", "daily")
    assert "завтра" in control.resume(store) and store.get("halted") == "daily"


def test_bootstrap_creates_user_files(tmp_path):
    root, home = tmp_path / "app", tmp_path / "user"
    root.mkdir()
    (root / "config.default.yaml").write_text("backend: native\n", encoding="utf-8")
    (root / ".env.example").write_text("ANTHROPIC_API_KEY=\n")
    config.bootstrap(home, root)
    assert (home / "data").is_dir() and (home / ".env").exists()
    expect = "backend: native\n" if sys.platform == "win32" else "backend: mt5linux\n"
    assert (home / "config.yaml").read_text() == expect
    (home / "config.yaml").write_text("mening sozlamam\n")
    config.bootstrap(home, root)  # mavjud faylni bosib yozmaydi
    assert (home / "config.yaml").read_text() == "mening sozlamam\n"


# --- .env ---
KEY = "sk-ant-api03-" + "A" * 40
TOK = "123456789:" + "B" * 35


def test_envfile_status_hides_values(tmp_path):
    p = tmp_path / ".env"
    envfile.update(p, {"ANTHROPIC_API_KEY": KEY})
    st = envfile.status(p)
    assert st == {"ANTHROPIC_API_KEY": True, "TELEGRAM_BOT_TOKEN": False, "TELEGRAM_CHAT_ID": False}


def test_envfile_preserves_other_lines_and_updates(tmp_path):
    p = tmp_path / ".env"
    p.write_text("# izoh\nANTHROPIC_API_KEY=\nLIVE_CONFIRM_ACCOUNT=\nTELEGRAM_CHAT_ID=\n")
    assert envfile.update(p, {"ANTHROPIC_API_KEY": KEY, "TELEGRAM_BOT_TOKEN": TOK}) == [
        "ANTHROPIC_API_KEY", "TELEGRAM_BOT_TOKEN"]
    lines = p.read_text().splitlines()
    assert lines[0] == "# izoh" and f"ANTHROPIC_API_KEY={KEY}" in lines and "LIVE_CONFIRM_ACCOUNT=" in lines
    assert lines[-1] == f"TELEGRAM_BOT_TOKEN={TOK}"
    assert envfile.update(p, {"ANTHROPIC_API_KEY": "  "}) == []  # bo'sh = o'zgarishsiz
    assert envfile.update(p, {"ANTHROPIC_API_KEY": None}) == ["ANTHROPIC_API_KEY"]
    assert "ANTHROPIC_API_KEY=\n" in p.read_text()


@pytest.mark.parametrize("name,val", [
    ("ANTHROPIC_API_KEY", KEY + "\nLIVE_CONFIRM_ACCOUNT=1"),
    ("ANTHROPIC_API_KEY", "sk-ant-short"),
    ("TELEGRAM_BOT_TOKEN", "abc"),
    ("TELEGRAM_CHAT_ID", "12 34"),
    ("LIVE_CONFIRM_ACCOUNT", "1234567"),
    ("PATH", "x"),
])
def test_envfile_rejects_bad_input(tmp_path, name, val):
    p = tmp_path / ".env"
    with pytest.raises(envfile.EnvError) as e:
        envfile.update(p, {name: val})
    assert val not in str(e.value)  # xato xabarida qiymat chiqmaydi
    assert not p.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX ruxsatlari")
def test_envfile_is_private(tmp_path):
    p = tmp_path / ".env"
    envfile.update(p, {"ANTHROPIC_API_KEY": KEY})
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


# --- HTTP server ---
@pytest.fixture
def web(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    (home / "config.yaml").write_text((config.ROOT / "config.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (home / ".env").write_text("ANTHROPIC_API_KEY=\n")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    srv = server.make_server(home, probe=data.Mt5Probe(probe=lambda c: {"state": "ok", "demo": True}))
    srv.ctx.check_key = lambda key, model: ""  # testda Claude'ga chiqilmaydi
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    port = srv.server_address[1]

    def call(method, path, body=None, *, token=True, host=None, origin=None, ctype="application/json"):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        h = {"Host": host or f"127.0.0.1:{port}"}
        if token:
            h["X-Token"] = srv.ctx.token
        if origin:
            h["Origin"] = origin
        if body is not None:
            h["Content-Type"] = ctype
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, raw

    call.home, call.srv, call.port = home, srv, port
    yield call
    srv.shutdown()
    srv.server_close()


def test_web_index_embeds_token_only_for_same_host(web):
    code, html = web("GET", "/", token=False)
    assert code == 200 and web.srv.ctx.token.encode() in html and b"__TOKEN__" not in html
    assert web("GET", "/", token=False, host="evil.example:80")[0] == 403  # DNS rebinding


def test_web_api_needs_token_and_matching_origin(web):
    assert web("GET", "/api/state", token=False)[0] == 401
    assert web("GET", "/api/state", origin="http://evil.example")[0] == 403
    code, raw = web("GET", "/api/state", origin=f"http://127.0.0.1:{web.port}")
    s = json.loads(raw)
    assert code == 200 and s["mt5"]["state"] in ("ok", "unknown") and s["bot"]["running"] is False
    assert s["config"]["mode"] == "demo" and s["keys"]["ANTHROPIC_API_KEY"] is False


def test_web_post_rules(web):
    assert web("POST", "/api/bot/stop", {}, token=False)[0] == 401
    assert web("POST", "/api/bot/stop", {}, origin="http://evil.example")[0] == 403
    assert web("POST", "/api/bot/stop", {}, ctype="text/plain")[0] == 415
    assert web("POST", "/api/nope", {})[0] == 404
    assert not engine.STOP_FILE.exists()


def test_web_stop_and_resume(web):
    assert web("POST", "/api/bot/stop", {})[0] == 200 and engine.STOP_FILE.exists()
    assert json.loads(web("GET", "/api/state")[1])["bot"]["stop_file"] is True
    assert web("POST", "/api/bot/resume", {})[0] == 200 and not engine.STOP_FILE.exists()


def test_web_keys_saved_but_never_returned(web, monkeypatch):
    code, raw = web("POST", "/api/keys", {"ANTHROPIC_API_KEY": KEY})
    assert code == 200 and KEY.encode() not in raw
    assert (web.home / ".env").read_text().count(KEY) == 1
    assert KEY.encode() not in web("GET", "/api/state")[1]
    assert json.loads(web("GET", "/api/state")[1])["keys"]["ANTHROPIC_API_KEY"] is True
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def test_web_keys_reject_injection(web):
    code, raw = web("POST", "/api/keys", {"ANTHROPIC_API_KEY": KEY + "\nLIVE_CONFIRM_ACCOUNT=1"})
    assert code == 409 and b"LIVE_CONFIRM" not in raw
    assert web("POST", "/api/keys", {"LIVE_CONFIRM_ACCOUNT": "1"})[0] == 409
    assert "LIVE_CONFIRM_ACCOUNT=1" not in (web.home / ".env").read_text()


def test_web_start_refused_without_api_key(web):
    code, raw = web("POST", "/api/bot/start", {})
    assert code == 409 and "ANTHROPIC_API_KEY" in json.loads(raw)["error"]


def test_web_stats_empty(web):
    s = json.loads(web("GET", "/api/stats")[1])
    assert s["periods"]["all"]["n"] == 0


def test_botproc_command_uses_module_when_not_frozen():
    assert botproc.command()[1:] == ["-m", "trader", "run"]
