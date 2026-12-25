"""Yangi ilova qismlari: sozlama, instrument tanlash, Telegram ulash, ishga tushirish, backtest."""
import hashlib
import io
import json
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest
from conftest import FakeMT5, make_bars
from test_dashboard import KEY, TOK, web  # noqa: F401

from trader import backtest, config, engine, symbols
from trader.broker import Broker, BrokerError, terminal_arg
from trader.dashboard import app, botproc, btjobs, data, launch, server, session, settings, telegram


def wait(ok, sec=10):
    end = time.time() + sec
    while time.time() < end:
        if ok():
            return True
        time.sleep(0.02)
    return False


# --- sozlamalar ---
def test_config_roundtrip_and_backup(tmp_path, cfg):
    p = tmp_path / "config.yaml"
    config.save(cfg, p)
    assert config.load(p) == cfg
    config.save(cfg, p)
    assert (tmp_path / "config.yaml.bak").exists() and not list(tmp_path.glob(".config.*"))


def test_old_config_without_new_fields_loads(cfg):
    d = cfg.model_dump()
    del d["strategy_params"], d["broker"]["terminal"]
    assert config.Config.model_validate(d).strategy_params == config.StrategyParams()


@pytest.mark.parametrize("body", [
    {"mode": "live"}, {"live_gate": {"min_demo_days": 0}}, {"broker": {"host": "0.0.0.0"}}, {"model": "x"},
    {"risk": {"max_drawdown_pct": 30}}, {"risk": {"risk_per_trade_pct": 50}}, {"risk": {"risk_per_trade_pct": 2, "daily_loss_pct": 1}},
    {"risk": {"capital_cap": 0}}, {"symbols": []}, {"schedule_utc": ["25:00"]}, {"schedule_utc": ["x"]}, {"schedule_utc": [5]},
    {"strategies": {"martingale": True}}, {"strategy_params": {"breakout": {"stop_atr": 0.1}}}, {"terminal": "/bin/sh"},
    {"symbols": [{"name": "A", "currencies": ["USD"]}] * 2},
])
def test_settings_refuse_forbidden_or_unsafe(cfg, body):
    with pytest.raises(settings.SettingsError):
        settings.draft(cfg, body)


def test_settings_apply_keeps_everything_else(tmp_path, cfg):
    p = tmp_path / "config.yaml"
    config.save(cfg, p)
    new = settings.apply(p, {"risk": {"capital_cap": 500}, "strategies": {"breakout": False, "trend_pullback": True, "range_reversal": True}})
    assert new.risk.capital_cap == 500 and new.risk.max_drawdown_pct == cfg.risk.max_drawdown_pct
    assert new.mode == cfg.mode == "demo" and new.live_gate == cfg.live_gate and new.broker == cfg.broker
    assert config.load(p) == new


# --- instrumentlar ---
def test_symbol_matching(cfg):
    b = Broker(cfg, FakeMT5(make_bars()))
    b.cfg.broker.backend = "native"
    rows = symbols.broker_symbols(b)
    got = {c["code"]: c["name"] for c in symbols.catalog(rows)}
    assert got["EURUSD"] == "EURUSD.m"  # savdo yopiq EURUSD emas
    assert got["XAUUSD"] == "GOLD" and got["SOLUSD"] == "SOLANA" and got["AAPL"] == "#AAPL"
    assert got["EURGBP"] is None and got["MSFT"] is None
    hit = symbols.search(rows, "tsl")
    assert hit[0]["name"] == "#TSLA" and hit[0]["kind"] == "stock" and hit[0]["currencies"] == ["USD"]
    fx = symbols.search(rows, "gbpusd")[0]
    assert fx["currencies"] == ["GBP", "USD"] and symbols.as_cfg(fx).kind == "forex"


@pytest.mark.parametrize("name,ok", [("EURUSD", 1), ("EURUSDm", 1), ("EURUSD.pro", 1), ("EURUSD-ECN", 1), ("XEURUSD", 0)])
def test_forex_suffixes(name, ok):
    s = {"name": name, "currency_base": "EUR", "currency_profit": "USD", "trade_mode": 4}
    assert bool(symbols.match(symbols.CATALOG[0], [s])) == bool(ok)


def test_similar_stock_name_is_not_matched():
    tsla = next(i for i in symbols.CATALOG if i.code == "SPY")
    s = {"name": "SPYX", "currency_base": "USD", "currency_profit": "USD", "trade_mode": 4}
    assert symbols.match(tsla, [s]) is None


def test_inspect_reports_missing_capital(cfg):
    b = Broker(cfg, FakeMT5(make_bars()))
    cfg.risk.capital_cap = 20
    r = symbols.inspect(b, cfg, "EURUSD", 200)
    assert r["problem"] == "capital" and r["need"] > 20
    b.mt5.symbol_info = lambda s: None
    assert symbols.inspect(b, cfg, "YOQ", 200)["problem"] == "error"


def test_wine_terminal_path(cfg):
    cfg.broker.terminal = "/home/u/.mt5/drive_c/Program Files/FxPro MT5/terminal64.exe"
    assert terminal_arg(cfg) == r"C:\Program Files\FxPro MT5\terminal64.exe"


# --- MT5 sessiyasi ---
def test_bridge_session_never_shuts_mt5_down(cfg):
    """Ko'prikdagi MT5 moduli bot bilan umumiy: shutdown botni ham uzib qo'yadi."""
    m = FakeMT5(make_bars())
    m.closed = False
    s = session.Session(lambda c: m, lambda: True, lambda c: True)
    assert data.probe_mt5(cfg, session=s)["state"] == "ok"
    s.drop()
    assert m.closed is False


def test_session_reconnects_and_reports_busy(cfg):
    made = []

    def conn(c):
        made.append(FakeMT5(make_bars()))
        return made[-1]
    s = session.Session(conn, lambda: True, lambda c: True)
    with s.use(cfg):
        pass
    with s.use(cfg):
        pass
    assert len(made) == 1
    made[0].terminal_info = lambda: None  # terminal qayta ochilgan
    with s.use(cfg):
        assert len(made) == 2
        out = []
        t = threading.Thread(target=lambda: out.append(data.probe_mt5(cfg, session=s)))
        t.start()
        t.join()
    assert out == [None]  # band: eski holat saqlanadi


# --- Telegram ---
class Tg:
    def __init__(self, *batches, webhook="", bad=False):
        self.batches, self.webhook, self.bad, self.sent = list(batches), webhook, bad, []

    def __call__(self, token, method, wait=0, **kw):
        if self.bad:
            raise telegram.TgError("нет")
        if method == "getMe":
            return {"username": "my_bot"}
        if method == "getWebhookInfo":
            return {"url": self.webhook}
        if method == "sendMessage":
            return self.sent.append(kw["chat_id"])
        time.sleep(0.01)
        b = self.batches.pop(0) if self.batches else []
        return b(self) if callable(b) else b


def msg(text, cid=5, typ="private", uid=1):
    return {"update_id": uid, "message": {"text": text, "chat": {"id": cid, "type": typ, "first_name": "Ali"}}}


def test_telegram_links_only_the_right_person():
    saved, tg = [], Tg()
    p = telegram.Pairing(saved.append, tg)
    st = p.start(TOK)
    nonce = st["link"].split("start=")[1]
    assert TOK not in json.dumps(st) and len(st["qr"]) == len(st["qr"][0])
    tg.batches += [[msg("/start notogri", 66), msg(f"/start {nonce}", 77, "group")]]
    assert wait(lambda: p.state().get("candidate"))
    assert not saved  # begona odam o'zi ulanib qolmaydi
    tg.batches += [[msg(f"/start {nonce}", 42, uid=3)]]
    assert wait(lambda: p.state()["state"] == "done")
    assert saved == [{"TELEGRAM_BOT_TOKEN": TOK, "TELEGRAM_CHAT_ID": "42"}] and wait(lambda: tg.sent == ["42"])


def test_telegram_manual_confirm_cancel_and_errors():
    saved, tg = [], Tg([msg("/start", 9)])
    p = telegram.Pairing(saved.append, tg)
    p.start(TOK)
    assert wait(lambda: p.state().get("candidate") == "Ali")
    p.confirm()
    assert saved[0]["TELEGRAM_CHAT_ID"] == "9" and p.state()["state"] == "done"
    p.start(TOK)
    p.cancel()
    assert p.state() == {"state": "idle"}
    with pytest.raises(telegram.TgError):
        p.confirm()
    with pytest.raises(telegram.TgError):
        telegram.Pairing(saved.append, Tg(webhook="https://x")).start(TOK)
    with pytest.raises(telegram.TgError):
        p.start("abc")


def test_telegram_errors_never_contain_token(monkeypatch):
    def boom(url, *a, **k):
        raise OSError(url)
    monkeypatch.setattr(telegram.urllib.request, "urlopen", boom)
    with pytest.raises(telegram.TgError) as e:
        telegram.call(TOK, "getMe")
    assert TOK not in str(e.value) and e.value.__suppress_context__


# --- ishga tushirish ---
def launcher(tmp_path, cfg, m=None, up=True, **kw):
    s = session.Session(lambda c: m or FakeMT5(make_bars()), lambda: True, lambda c: True)
    kw = {"running": lambda: up, "reach": lambda c: True, "opener": lambda p, h: None, "start_bot": lambda h: None, "wait": 0.1, "win": False, **kw}
    return launch.Launcher(tmp_path, lambda: cfg, s, **kw)


def finish(ln):
    ln.start()
    assert wait(lambda: not ln.state()["busy"])
    return {s["id"]: s for s in ln.state()["steps"]}


def test_launch_happy_path(tmp_path, cfg, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    started = []
    st = finish(launcher(tmp_path, cfg, start_bot=started.append))
    assert all(s["status"] == "ok" for s in st.values()) and started == [tmp_path]
    assert "bridge" not in finish(launcher(tmp_path, cfg, win=True))


def test_launch_never_starts_bot_on_real_account(tmp_path, cfg, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    started = []
    st = finish(launcher(tmp_path, cfg, FakeMT5(make_bars(), demo=False), start_bot=started.append))
    assert st["ready"]["status"] == "fail" and "реальный" in st["ready"]["message"] and not started


def test_launch_explains_what_is_missing(tmp_path, cfg, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(launch, "find_terminals", lambda: [])
    assert finish(launcher(tmp_path, cfg, up=False))["terminal"]["status"] == "fail"
    monkeypatch.setattr(launch, "find_terminals", lambda: ["/w/drive_c/a", "/w/drive_c/b"])
    assert finish(launcher(tmp_path, cfg, up=False))["terminal"]["action"] == "pick"
    assert finish(launcher(tmp_path, cfg))["key"]["action"] == "key"
    monkeypatch.setattr(config, "ROOT", tmp_path)
    assert finish(launcher(tmp_path, cfg, reach=lambda c: False))["bridge"]["action"] == "bridge"


def test_bridge_binds_only_to_localhost(tmp_path, cfg, monkeypatch):
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "mt5server.exe").write_bytes(b"x")
    ran = []
    monkeypatch.setattr(launch, "_spawn", lambda cmd, log, env=None: ran.append((cmd, env)))
    monkeypatch.setattr(launch.shutil, "which", lambda n: "/usr/bin/wine")
    cfg.broker.host = "0.0.0.0"
    launch.start_bridge(cfg, tmp_path, "/h/.mt5/drive_c/P/terminal64.exe")
    cmd, env = ran[0]
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1" and env["WINEPREFIX"] == "/h/.mt5"


def test_bridge_download_checks_hash(tmp_path):
    body = b"exe"

    def fetch(digest, url=launch.BRIDGE_URL + "1/mt5server.exe"):
        rel = [{"assets": [{"name": "mt5server.exe", "digest": digest, "browser_download_url": url}]}]

        @contextmanager
        def get(u, timeout=0):
            yield io.BytesIO(json.dumps(rel).encode() if u == launch.BRIDGE_API else body)
        return get
    good, dst = "sha256:" + hashlib.sha256(body).hexdigest(), tmp_path / "vendor" / "mt5server.exe"
    for bad in (fetch("sha256:00"), fetch(None), fetch(good, "https://evil.example/mt5server.exe")):
        with pytest.raises(launch.StepError):
            launch.download_bridge(tmp_path, bad)
        assert not dst.exists()
    launch.download_bridge(tmp_path, fetch(good))
    assert dst.read_bytes() == body and list(dst.parent.iterdir()) == [dst]


def test_quit_file_stops_bot_between_cycles():
    engine.QUIT_FILE.write_text("q")
    with pytest.raises(engine.Quit):
        engine.pause(60)
    calls = []

    class E:
        def due(self, now): return ""
        def guard(self): calls.append(1)
    with pytest.raises(engine.Quit):
        engine.run_forever(None, E)
    assert calls == [1]  # joriy sikl tugaydi, keyin chiqadi


def test_botproc_quit_requests_and_waits(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(botproc, "running", lambda h: not (h / "data" / "quit").exists())
    assert "выключен" in botproc.quit(tmp_path)
    monkeypatch.setattr(botproc, "running", lambda h: True)
    with pytest.raises(botproc.BotError):
        botproc.quit(tmp_path, wait=0.1)


# --- backtest ---
def trades(r, weeks=40):
    t = pd.date_range("2024-01-01", periods=len(r), freq=pd.Timedelta(weeks=weeks) / len(r))
    return pd.DataFrame({"opened": t, "closed": t, "symbol": "X", "strategy": "breakout", "side": "buy", "r": r})


def test_verdicts():
    rng = np.random.default_rng(0)
    assert backtest.analyze(trades(rng.normal(0.4, 1, 300)))["verdict"] == "positive"
    assert backtest.analyze(trades(rng.normal(-0.4, 1, 300)))["verdict"] == "negative"
    assert backtest.analyze(trades(rng.normal(0, 1, 300)))["verdict"] == "unproven"
    assert backtest.analyze(trades(np.ones(20)))["verdict"] == "few"
    assert backtest.analyze(trades(np.ones(3)).iloc[:0])["verdict"] == "few"


def test_edge_that_died_is_not_positive():
    r = np.concatenate([np.random.default_rng(1).normal(0.8, 1, 280), np.full(120, -0.05)])
    a = backtest.analyze(trades(r))
    assert a["low"] > 0 and a["verdict"] == "unproven"


def test_more_trials_and_correlation_widen_interval():
    t = trades(np.random.default_rng(2).normal(0.2, 1, 200))
    a, b = backtest.interval(t), backtest.interval(t, trials=20)
    assert b[0] < a[0] and b[1] > a[1]
    copies = pd.concat([t] * 4, ignore_index=True)  # bir xil bitim 4 juftlikda: yangi dalil emas
    assert backtest.interval(copies)[0] == pytest.approx(a[0], abs=1e-9)


def test_backtest_jobs_cache_history_and_trials(tmp_path, cfg):
    m, loads = FakeMT5(make_bars(6000)), []
    orig = m.copy_rates_from_pos
    m.copy_rates_from_pos = lambda *a: loads.append(1) or orig(*a)
    j = btjobs.Jobs(tmp_path, session.Session(lambda c: m, lambda: True, lambda c: True))

    def go(c):
        j.start(c, ["EURUSD"], 365)
        assert wait(lambda: not j.state()["running"], 60) and not j.state()["error"], j.state()
        return j.result(j.state()["runs"][0]["id"])
    assert go(cfg)["result"]["trials"] == 1 and go(cfg)["result"]["trials"] == 1  # takror = yangi variant emas
    cfg.strategy_params.breakout.bars = 40
    r = go(cfg)
    assert r["result"]["trials"] == 2 and r["params"]["breakout"]["bars"] == 40
    assert len(loads) == 1 and len(j.state()["runs"]) == 3
    m.symbol_info = lambda s: None  # MT5 yo'q: kesh ishlaydi
    go(cfg)
    j.start(cfg, ["YOQ"], 90)
    assert wait(lambda: not j.state()["running"]) and "истории" in j.state()["error"]


def test_backtest_does_not_touch_orders(tmp_path, cfg):
    m = FakeMT5(make_bars(3000))
    j = btjobs.Jobs(tmp_path, session.Session(lambda c: m, lambda: True, lambda c: True))
    j.start(cfg, ["EURUSD"], 90)
    assert wait(lambda: not j.state()["running"], 60) and m.sent == []


# --- HTTP ---
def test_web_settings_and_live_mode_locked(web):  # noqa: F811
    s = json.loads(web("GET", "/api/settings")[1])
    assert s["bounds"]["breakout"]["stop_atr"][:2] == [1, 2.5] and "mode" not in s
    code, raw = web("POST", "/api/settings", {"risk": {"capital_cap": 321}})
    assert code == 200 and json.loads(raw)["settings"]["risk"]["capital_cap"] == 321
    assert web("POST", "/api/settings", {"mode": "live"})[0] == 409
    assert config.load(web.home / "config.yaml").mode == "demo"


def test_web_dead_key_is_not_saved(web):  # noqa: F811
    web.srv.ctx.check_key = lambda k, m: server.DEAD_KEY
    assert web("POST", "/api/keys", {"ANTHROPIC_API_KEY": KEY})[0] == 409
    assert KEY not in (web.home / ".env").read_text()


def test_web_index_has_inlined_assets_and_open_is_whitelisted(web, monkeypatch):  # noqa: F811
    html = web("GET", "/", token=False)[1].decode()
    assert "/*JS*/" not in html and "/*CSS*/" not in html and "Инструменты" in html and 'lang="ru"' in html
    opened = []
    monkeypatch.setattr(server.webbrowser, "open", opened.append)
    assert web("POST", "/api/open", {"what": "https://evil.example"})[0] == 409 and not opened
    assert web("POST", "/api/open", {"what": "botfather"})[0] == 200 and opened == ["https://t.me/BotFather"]


def test_web_restart_needed_after_change(web, monkeypatch):  # noqa: F811
    monkeypatch.setattr(botproc, "running", lambda h: True)
    pid = web.home / "data" / "bot.pid"
    pid.write_text("1")
    import os
    os.utime(web.home / "config.yaml", (1, 1))
    assert web.srv.ctx.restart_needed() is False
    os.utime(pid, (2, 2))
    web("POST", "/api/settings", {"risk": {"capital_cap": 300}})
    assert json.loads(web("GET", "/api/state")[1])["restart_needed"] is True


def test_activity_feed(tmp_path):
    from trader.store import Store
    st = Store(tmp_path / "t.db")
    st.log("scan", checked=3, closed=0, failed=[], found=0)
    st.log("boshqa", x=1)
    a = data.activity(data.open_ro(tmp_path / "t.db"))
    assert len(a) == 1 and a[0]["checked"] == 3 and datetime.fromisoformat(a[0]["ts"]).tzinfo == timezone.utc


def test_second_launch_finds_running_app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    (tmp_path / "data").mkdir()
    assert app.already_open() is None
    srv = server.make_server(tmp_path)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (tmp_path / "data" / "app.json").write_text(json.dumps({"port": srv.server_address[1]}))
    assert app.already_open() == f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()
    srv.server_close()


def test_broker_error_is_user_facing(web):  # noqa: F811
    def boom(cfg):
        raise BrokerError("MetaTrader 5 не открыт")
    web.srv.ctx.broker_symbols = boom
    code, raw = web("GET", "/api/instruments/catalog")
    assert code == 409 and "не открыт" in json.loads(raw)["error"]
