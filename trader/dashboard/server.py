"""Mahalliy dashboard serveri. Faqat 127.0.0.1; har so'rovda Host, Origin va maxfiy token tekshiriladi."""
from __future__ import annotations

import hmac
import json
import os
import secrets
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import config, control
from ..store import Store
from . import botproc, data, envfile

STATIC = Path(__file__).parent / "static"
MAX_BODY = 8192
HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                               "connect-src 'self'",
}


class Ctx:
    def __init__(self, home: Path, probe: data.Mt5Probe | None = None):
        self.home, self.token = home, secrets.token_urlsafe(32)
        self.probe = probe or data.Mt5Probe()

    def cfg(self):
        try:
            return config.load(self.home / "config.yaml"), None
        except Exception as e:  # noqa: BLE001
            return None, str(e)[:300]

    def state(self) -> dict:
        cfg, err = self.cfg()
        c = data.open_ro(self.home / "data" / "trader.db")
        try:
            now = datetime.now(timezone.utc)
            nxt = data.next_check(cfg.schedule_utc, now) if cfg else None
            return {
                "now": now.isoformat(), "bot": data.bot_state(self.home, c),
                "mt5": self.probe.get(cfg) if cfg else {"state": "error", "message": "config.yaml xato"},
                "next_check": nxt.isoformat() if nxt else None,
                "config": {"mode": cfg.mode, "backend": cfg.broker.backend, "symbols": [s.name for s in cfg.symbols],
                           "schedule": cfg.schedule_utc, "error": None,
                           "risk": {"max_trades_per_day": cfg.risk.max_trades_per_day,
                                    "max_open_positions": cfg.risk.max_open_positions,
                                    "daily_loss_pct": cfg.risk.daily_loss_pct,
                                    "max_drawdown_pct": cfg.risk.max_drawdown_pct}} if cfg else {"error": err},
                "keys": envfile.status(self.home / ".env"),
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
            return control.resume(store) or "Davom ettirildi."
        finally:
            store.db.close()

    def set_keys(self, body: dict) -> dict:
        values: dict[str, str | None] = {k: v for k, v in body.items() if k in envfile.FIELDS and isinstance(v, str)}
        for k in body.get("clear") or []:
            if k in envfile.FIELDS:
                values[k] = None
        unknown = [k for k in body if k not in envfile.FIELDS and k != "clear"]
        if unknown:
            raise envfile.EnvError("Noma'lum maydon")
        changed = envfile.update(self.home / ".env", values)
        for k in changed:  # dashboard jarayonining o'zi ham yangi qiymatni ko'rsin
            if values[k] is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = values[k].strip()
        return {"changed": changed, "restart_needed": bool(changed) and data.lock.is_held(self.home / "data" / "lock")}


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
            return self._json(403, {"ok": False, "error": "taqiqlangan"})
        path = self.path.split("?", 1)[0]
        if path == "/":
            html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", self.ctx.token)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if not path.startswith("/api/"):
            return self._json(404, {"ok": False, "error": "topilmadi"})
        if not self._authorized():
            return self._json(401, {"ok": False, "error": "token kerak"})
        routes = {"/api/state": self.ctx.state, "/api/stats": self.ctx.stats,
                  "/api/log": lambda: {"lines": botproc.log_tail(self.ctx.home)}}
        if path not in routes:
            return self._json(404, {"ok": False, "error": "topilmadi"})
        try:
            self._json(200, routes[path]())
        except Exception as e:  # noqa: BLE001
            self._json(500, {"ok": False, "error": type(e).__name__})

    def do_POST(self) -> None:  # noqa: N802
        if not self._origin_ok():
            return self._json(403, {"ok": False, "error": "taqiqlangan"})
        if not self._authorized():
            return self._json(401, {"ok": False, "error": "token kerak"})
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json(415, {"ok": False, "error": "application/json kerak"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._json(413, {"ok": False, "error": "so'rov katta"})
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"ok": False, "error": "JSON noto'g'ri"})
        c = self.ctx
        actions = {
            "/api/bot/start": lambda: {"message": botproc.start(c.home)},
            "/api/bot/stop": lambda: (control.stop(), {"message": "Yangi bitimlar to'xtatildi."})[1],
            "/api/bot/resume": lambda: {"message": c.resume()},
            "/api/bot/kill": lambda: {"message": botproc.kill(c.home)},
            "/api/keys": lambda: c.set_keys(body),
            "/api/mt5/refresh": lambda: {"mt5": c.probe.get(c.cfg()[0], force=True) if c.cfg()[0] else {}},
        }
        path = self.path.split("?", 1)[0]
        if path not in actions:
            return self._json(404, {"ok": False, "error": "topilmadi"})
        try:
            self._json(200, {"ok": True, **actions[path]()})
        except (botproc.BotError, envfile.EnvError) as e:
            self._json(409, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"ok": False, "error": type(e).__name__})


def make_server(home: Path, port: int = 0, probe: data.Mt5Probe | None = None) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.ctx = Ctx(home, probe)  # type: ignore[attr-defined]
    return srv
