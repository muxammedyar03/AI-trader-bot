"""Mahalliy dashboard serveri. Faqat 127.0.0.1; har so'rovda Host, Origin va maxfiy token tekshiriladi."""
from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import time
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import config, control, symbols
from ..broker import BrokerError
from ..store import Store
from . import botproc, btjobs, data, envfile, launch, settings, telegram
from .session import Session

STATIC = Path(__file__).parent / "static"
MAX_BODY = 32768
HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                               "connect-src 'self'",
}


DEAD_KEY = "Claude не принял ключ. Скопируйте его ещё раз."


def check_claude_key(key: str, model: str) -> str:
    """Bepul so'rov: kalit ishlaydimi va model ochiqmi. Bo'sh satr = hammasi joyida."""
    import anthropic
    try:
        anthropic.Anthropic(api_key=key, timeout=20, max_retries=1).models.retrieve(model)
        return ""
    except anthropic.AuthenticationError:
        return DEAD_KEY
    except (anthropic.PermissionDeniedError, anthropic.NotFoundError):
        return f"Ключ верный, но модель {model} для него недоступна. Выберите другую модель."
    except anthropic.APIError:
        return "Ключ сохранён, но проверить его не удалось: нет связи с Claude."


class UserError(RuntimeError):
    pass


EXPECTED = (UserError, botproc.BotError, envfile.EnvError, settings.SettingsError, telegram.TgError, btjobs.BtError,
            launch.StepError, BrokerError)


class Ctx:
    def __init__(self, home: Path, probe: data.Mt5Probe | None = None, session: Session | None = None):
        self.home, self.token = home, secrets.token_urlsafe(32)
        self.session = session or Session()
        self.probe = probe or data.Mt5Probe(probe=lambda cfg: data.probe_mt5(cfg, session=self.session))
        self.launcher = launch.Launcher(home, self.must_cfg, self.session)
        self.jobs = btjobs.Jobs(home, self.session)
        self.tg = telegram.Pairing(self.save_env)
        self.check_key = check_claude_key
        self.last_seen, self._syms, self._write = time.time(), (0.0, None, []), threading.Lock()

    # --- sozlama ---
    def cfg(self):
        try:
            return config.load(self.home / "config.yaml"), None
        except Exception as e:  # noqa: BLE001
            return None, str(e)[:300]

    def must_cfg(self):
        cfg, err = self.cfg()
        if cfg is None:
            raise UserError(f"Ошибка в config.yaml: {err}")
        return cfg

    def settings(self) -> dict:
        cfg = self.must_cfg()
        d = cfg.model_dump()
        schema = {k: v["properties"] for k, v in config.StrategyParams.model_json_schema()["$defs"].items()}
        return {"symbols": d["symbols"], "schedule_utc": d["schedule_utc"], "strategies": d["strategies"],
                "strategy_params": d["strategy_params"], "risk": {k: d["risk"][k] for k in settings.RISK},
                "model": cfg.claude.model, "terminal": cfg.broker.terminal,
                "defaults": config.StrategyParams().model_dump(),
                "bounds": {n: {k: [p["minimum"], p["maximum"], p["type"] == "integer"] for k, p in schema[c].items()}
                           for n, c in (("trend_pullback", "TrendParams"), ("range_reversal", "RangeParams"),
                                        ("breakout", "BreakoutParams"))},
                "risk_bounds": {k: [p.get("minimum", p.get("exclusiveMinimum")), p.get("maximum")]
                                for k, p in config.RiskCfg.model_json_schema()["properties"].items() if k in settings.RISK}}

    def apply(self, body: dict) -> dict:
        with self._write:
            settings.apply(self.home / "config.yaml", body)
        return {"message": "Сохранено.", "settings": self.settings(), "restart_needed": self.restart_needed()}

    def restart_needed(self) -> bool:
        """Bot ishga tushgandan keyin sozlama yoki kalit o'zgarganmi."""
        d = self.home / "data"
        if not botproc.running(self.home):
            return False
        try:
            born = (d / "bot.pid").stat().st_mtime
        except OSError:
            return False
        return any(p.exists() and p.stat().st_mtime > born for p in (self.home / "config.yaml", d / "key_changed"))

    # --- holat ---
    def state(self) -> dict:
        cfg, err = self.cfg()
        c = data.open_ro(self.home / "data" / "trader.db")
        try:
            now = datetime.now(timezone.utc)
            nxt = data.next_check(cfg.schedule_utc, now) if cfg else None
            return {
                "now": now.isoformat(), "bot": data.bot_state(self.home, c),
                "mt5": self.probe.get(cfg) if cfg else {"state": "error", "message": "Ошибка в config.yaml"},
                "next_check": nxt.isoformat() if nxt else None,
                "config": {"mode": cfg.mode, "backend": cfg.broker.backend, "symbols": [s.name for s in cfg.symbols],
                           "schedule": cfg.schedule_utc, "error": None, "strategies": cfg.strategies,
                           "risk": {k: getattr(cfg.risk, k) for k in (*settings.RISK, "max_drawdown_pct")}}
                if cfg else {"error": err},
                "keys": envfile.status(self.home / ".env"), "restart_needed": self.restart_needed(),
                "launch": self.launcher.state(), "activity": data.activity(c),
            }
        finally:
            if c:
                c.close()

    def stats(self) -> dict:
        c = data.open_ro(self.home / "data" / "trader.db")
        try:
            return data.stats(c, datetime.now(timezone.utc))
        finally:
            if c:
                c.close()

    def resume(self) -> str:
        store = Store(self.home / "data" / "trader.db")
        try:
            return control.resume(store) or "Бот снова открывает сделки."
        finally:
            store.db.close()

    # --- kalitlar ---
    def save_env(self, values: dict[str, str | None]) -> list[str]:
        with self._write:
            changed = envfile.update(self.home / ".env", values)
        for k in changed:  # dashboard jarayonining o'zi ham yangi qiymatni ko'rsin
            if values[k] is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = values[k].strip()
        if "ANTHROPIC_API_KEY" in changed:
            (self.home / "data").mkdir(parents=True, exist_ok=True)
            (self.home / "data" / "key_changed").touch()
        return changed

    def set_keys(self, body: dict) -> dict:
        values: dict[str, str | None] = {k: v for k, v in body.items() if k in envfile.FIELDS and isinstance(v, str)}
        for k in body.get("clear") or []:
            if k in envfile.FIELDS:
                values[k] = None
        if [k for k in body if k not in envfile.FIELDS and k != "clear"]:
            raise envfile.EnvError("Неизвестное поле")
        note, key = "", (values.get("ANTHROPIC_API_KEY") or "").strip()
        if key and envfile.FIELDS["ANTHROPIC_API_KEY"].fullmatch(key):
            cfg = self.cfg()[0]
            note = self.check_key(key, cfg.claude.model if cfg else settings.MODELS[1])
            if note == DEAD_KEY:
                raise envfile.EnvError(note)
        changed = self.save_env(values)
        return {"changed": changed, "note": note, "restart_needed": self.restart_needed()}

    def tg_test(self) -> dict:
        from .. import notify
        tok, chat = notify.creds(self.home)
        if not (tok and chat):
            raise UserError("Сначала подключите Telegram.")
        telegram.call(tok, "sendMessage", chat_id=chat, text="Проверка связи: AI Trader может вам писать.")
        return {"message": "Сообщение отправлено, проверьте Telegram."}

    # --- instrumentlar ---
    def broker_symbols(self, cfg) -> list[dict]:
        at, term, rows = self._syms
        if not rows or term != cfg.broker.terminal or time.time() - at > 600:
            with self.session.use(cfg) as b:
                rows = symbols.broker_symbols(b)
            self._syms = (time.time(), cfg.broker.terminal, rows)
        return rows

    def catalog(self) -> dict:
        return {"items": symbols.catalog(self.broker_symbols(self.must_cfg()))}

    def search(self, q: str) -> dict:
        return {"items": symbols.search(self.broker_symbols(self.must_cfg()), q[:40]) if len(q.strip()) > 1 else []}

    def inspect(self, body: dict) -> dict:
        cfg, names = self.must_cfg(), [str(n) for n in (body.get("names") or [])][:5]
        with self.session.use(cfg) as b:
            eq = float(b.account().equity)
            return {"items": [symbols.inspect(b, cfg, n, eq) for n in names], "capital": symbols.capital(cfg, eq)}

    # --- backtest ---
    def bt_start(self, body: dict) -> dict:
        cfg = settings.draft(self.must_cfg(), {k: body[k] for k in ("strategies", "strategy_params") if k in body})
        known = {s.name for s in cfg.symbols}
        names = [n for n in (body.get("symbols") or []) if n in known]
        days = body.get("days")
        if days not in (90, 180, 365, 730, 1095):
            raise UserError("Неверный период.")
        return self.jobs.start(cfg, names, days)

    def open(self, what: str) -> dict:
        url = {"botfather": "https://t.me/BotFather", "claude_keys": "https://platform.claude.com/settings/keys",
               "telegram": self.tg.state().get("link")}.get(what)
        if what == "folder":
            url = self.home.resolve().as_uri()
        if not url:
            raise UserError("Нечего открывать.")
        webbrowser.open(url)
        return {}

    def download_bridge(self) -> dict:
        launch.download_bridge(self.home)
        return {"message": "Файл моста загружен и проверен."}


class Handler(BaseHTTPRequestHandler):
    server_version = "AITrader"

    def log_message(self, *a) -> None:  # noqa: D401
        pass

    @property
    def ctx(self) -> Ctx:
        return self.server.ctx  # type: ignore[attr-defined]

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode(), "application/json; charset=utf-8")

    def _origin_ok(self) -> bool:
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:  # DNS rebinding'dan himoya
            return False
        o = self.headers.get("Origin")
        return o is None or o in {f"http://{h}" for h in hosts}

    def _authorized(self) -> bool:
        return hmac.compare_digest(self.headers.get("X-Token", ""), self.ctx.token)

    def do_GET(self) -> None:  # noqa: N802
        if not self._origin_ok():
            return self._json(403, {"ok": False, "error": "запрещено"})
        path = self.path.split("?", 1)[0]
        if path == "/":
            css, js, html = ((STATIC / n).read_text(encoding="utf-8") for n in ("app.css", "app.js", "index.html"))
            html = html.replace("/*CSS*/", css).replace("/*JS*/", js).replace("__TOKEN__", self.ctx.token)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if not path.startswith("/api/"):
            return self._json(404, {"ok": False, "error": "не найдено"})
        if not self._authorized():
            return self._json(401, {"ok": False, "error": "нужен токен"})
        c, q = self.ctx, {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        c.last_seen = time.time()
        routes = {
            "/api/state": c.state, "/api/stats": c.stats, "/api/settings": c.settings,
            "/api/log": lambda: {"lines": botproc.log_tail(c.home, 200)},
            "/api/telegram": c.tg.state, "/api/backtest": c.jobs.state,
            "/api/backtest/result": lambda: c.jobs.result(q.get("id", "")),
            "/api/instruments/catalog": c.catalog, "/api/instruments/search": lambda: c.search(q.get("q", "")),
            "/api/terminals": lambda: {"items": launch.find_terminals()},
        }
        self._run(path, routes, {})

    def _run(self, path: str, routes: dict, extra: dict) -> None:
        if path not in routes:
            return self._json(404, {"ok": False, "error": "не найдено"})
        try:
            self._json(200, {**extra, **(routes[path]() or {})})
        except EXPECTED as e:
            self._json(409, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"ok": False, "error": f"Внутренняя ошибка: {type(e).__name__}"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._origin_ok():
            return self._json(403, {"ok": False, "error": "запрещено"})
        if not self._authorized():
            return self._json(401, {"ok": False, "error": "нужен токен"})
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json(415, {"ok": False, "error": "нужен application/json"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._json(413, {"ok": False, "error": "слишком большой запрос"})
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"ok": False, "error": "неверный JSON"})
        c = self.ctx
        c.last_seen = time.time()
        text = lambda k: str(body.get(k) or "")  # noqa: E731
        self._run(self.path.split("?", 1)[0], {
            "/api/launch": lambda: {"launch": c.launcher.start()},
            "/api/bot/start": lambda: {"message": botproc.start(c.home)},
            "/api/bot/stop": lambda: (control.stop(), {"message": "Новые сделки на паузе. Открытые остаются под контролем."})[1],
            "/api/bot/resume": lambda: {"message": c.resume()},
            "/api/bot/quit": lambda: {"message": botproc.quit(c.home)},
            "/api/bot/restart": lambda: {"message": botproc.restart(c.home)},
            "/api/bot/kill": lambda: {"message": botproc.kill(c.home)},
            "/api/keys": lambda: c.set_keys(body),
            "/api/settings": lambda: c.apply(body),
            "/api/telegram/start": lambda: c.tg.start(text("token")),
            "/api/telegram/confirm": lambda: c.tg.confirm() or c.tg.state(),
            "/api/telegram/cancel": c.tg.cancel,
            "/api/telegram/test": c.tg_test,
            "/api/instruments/inspect": lambda: c.inspect(body),
            "/api/backtest/start": lambda: c.bt_start(body),
            "/api/backtest/cancel": c.jobs.cancel,
            "/api/bridge/download": c.download_bridge,
            "/api/open": lambda: c.open(text("what")),
            "/api/mt5/refresh": lambda: {"mt5": c.probe.get(c.must_cfg(), force=True)},
        }, {"ok": True})


def make_server(home: Path, port: int = 0, probe: data.Mt5Probe | None = None,
                session: Session | None = None) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.ctx = Ctx(home, probe, session)  # type: ignore[attr-defined]
    return srv
