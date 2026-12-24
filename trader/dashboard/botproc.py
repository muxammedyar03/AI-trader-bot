"""Bot jarayonini ishga tushirish va to'xtatish. Order yubormaydi: faqat `trader run` ni boshqaradi."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .. import config, lock
from . import envfile


class BotError(RuntimeError):
    pass


def command() -> list[str]:
    if config.FROZEN:
        return [sys.executable, "--bot", "run"]
    return [sys.executable, "-m", "trader", "run"]


def log_tail(home: Path, n: int = 40) -> list[str]:
    p = home / "data" / "bot.log"
    if not p.exists():
        return []
    return p.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]


def start(home: Path) -> str:
    if lock.is_held(home / "data" / "lock"):
        raise BotError("Bot allaqachon ishlayapti.")
    if not (envfile.status(home / ".env")["ANTHROPIC_API_KEY"] or os.environ.get("ANTHROPIC_API_KEY")):
        raise BotError("Avval Sozlamalarda ANTHROPIC_API_KEY ni kiriting.")
    log = home / "data" / "bot.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.exists() and log.stat().st_size > 5_000_000:
        log.write_text("", encoding="utf-8")
    env = {**os.environ, "TRADER_HOME": str(home), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if sys.platform == "win32":
        flags = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        flags = {"start_new_session": True}
    with open(log, "ab") as out:
        p = subprocess.Popen(command(), cwd=None if config.FROZEN else str(config.ROOT), env=env, stdin=subprocess.DEVNULL,
                             stdout=out, stderr=out, **flags)
    for _ in range(50):  # ulanish xatosi bo'lsa jarayon bir-ikki soniyada o'zi chiqib ketadi
        time.sleep(0.1)
        if p.poll() is not None:
            tail = " | ".join(log_tail(home, 3))[-300:]
            raise BotError(f"Bot ishga tushmadi. {tail}")
    return "Bot ishga tushdi."


def kill(home: Path) -> str:
    if not lock.is_held(home / "data" / "lock"):
        raise BotError("Bot ishlamayapti.")
    try:
        pid = int((home / "data" / "bot.pid").read_text())
    except (OSError, ValueError):
        raise BotError("Bot jarayoni topilmadi. Uni terminal yoki Task Manager orqali yoping.") from None
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        os.kill(pid, signal.SIGTERM)
    return "Bot jarayoni o'chirildi. Ochiq pozitsiyalarning stop/maqsadlari brokerda turibdi."
