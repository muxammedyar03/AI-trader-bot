"""Ilova: Windows'da o'z oynasi (pywebview), Linux'da brauzerning alohida oynasi."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from .. import config

SPLASH = """<!doctype html><meta charset="utf-8"><body style="margin:0;height:100vh;display:grid;place-items:center;
background:#e9eef2;color:#13242f;font:20px system-ui,'Segoe UI',sans-serif">AI Trader запускается…</body>"""
IDLE = 900  # brauzer yopilgach server shuncha soniyadan keyin o'zi yopiladi (bot alohida jarayon, ishlayveradi)


def serve():
    from dotenv import load_dotenv

    from . import server  # og'ir importlar oyna ko'ringandan keyin
    config.bootstrap()
    load_dotenv(config.HOME / ".env")
    srv = server.make_server(config.HOME)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/"


def already_open() -> str | None:
    """Boshqa nusxa ishlayotgan bo'lsa uning manzili: ikkinchi server ochilmaydi."""
    try:
        port = int(json.loads((config.HOME / "data" / "app.json").read_text())["port"])
        url = f"http://127.0.0.1:{port}/"
        with urllib.request.urlopen(url, timeout=2) as r:
            return url if r.headers.get("Server", "").startswith("AITrader") else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def open_browser(url: str) -> None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        if exe := shutil.which(name):
            subprocess.Popen([exe, f"--app={url}", "--window-size=1240,860"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return
    webbrowser.open(url)


def smoke() -> None:
    """Yig'ilgan ilovani tekshirish (CI): server, resurslar va modullar joyidami. Oyna ochilmaydi."""
    from . import telegram
    srv, url = serve()
    page = urllib.request.urlopen(url, timeout=10).read().decode()
    req = urllib.request.Request(url + "api/settings", headers={"X-Token": srv.ctx.token})
    assert "Инструменты" in page and json.loads(urllib.request.urlopen(req, timeout=10).read())["strategies"]
    assert telegram.qr_rows("test") and srv.ctx.check_key and __import__("anthropic")
    print("smoke ok")


def main() -> None:
    for name in ("stdout", "stderr"):  # --windowed yig'ilgan ilovada oqimlar yo'q
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    try:
        import webview  # type: ignore
        win = webview.create_window("AI Trader", html=SPLASH, width=1240, height=860, min_size=(420, 560))

        def boot() -> None:
            try:
                win.load_url(serve()[1])
            except Exception as e:  # noqa: BLE001
                win.load_html(SPLASH.replace("AI Trader запускается…", f"Не удалось запустить: {type(e).__name__}"))

        webview.start(boot)  # oyna yopilguncha; bot alohida jarayon, ishlayveradi
        return
    except Exception:  # noqa: BLE001  pywebview yo'q yoki WebView2 o'rnatilmagan
        pass
    if url := already_open():
        return open_browser(url)
    srv, url = serve()
    info = config.HOME / "data" / "app.json"
    info.write_text(json.dumps({"port": srv.server_address[1]}))
    print(f"AI Trader: {url}\nЗакрыть: Ctrl+C")
    open_browser(url)
    c = srv.ctx
    try:
        while time.time() - c.last_seen < IDLE or c.jobs.state()["running"] or c.launcher.state()["busy"]:
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    info.unlink(missing_ok=True)
