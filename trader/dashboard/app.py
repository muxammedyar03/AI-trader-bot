"""Dashboard ilovasi: pywebview oynasi (Windows), bo'lmasa brauzer."""
from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser

from dotenv import load_dotenv

from .. import config
from . import server


def main() -> None:
    for name in ("stdout", "stderr"):  # --windowed yig'ilgan ilovada oqimlar yo'q
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    config.bootstrap()
    load_dotenv(config.HOME / ".env")
    srv = server.make_server(config.HOME)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        import webview  # type: ignore
        webview.create_window("AI Trader", url, width=1200, height=820)
        webview.start()  # oyna yopilguncha; bot alohida jarayon sifatida ishlashda davom etadi
        return
    except Exception:  # noqa: BLE001  pywebview yo'q yoki WebView2 o'rnatilmagan
        pass
    print(f"Dashboard: {url}\nTo'xtatish: Ctrl+C")
    webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
