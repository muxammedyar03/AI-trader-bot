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


def running(home: Path) -> bool:
    return (home / "data").is_dir() and lock.is_held(home / "data" / "lock")


def start(home: Path) -> str:
    if running(home):
        raise BotError("Бот уже работает.")
    if not (envfile.status(home / ".env")["ANTHROPIC_API_KEY"] or os.environ.get("ANTHROPIC_API_KEY")):
        raise BotError("Сначала добавьте ключ Claude (ANTHROPIC_API_KEY) в настройках.")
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
            raise BotError(f"Бот не запустился. {tail}")
    return "Бот запущен."


def quit(home: Path, wait: float = 20) -> str:
    """Toza o'chirish: bot joriy tekshiruvni tugatib, o'zi chiqadi. Order o'rtasida uzilmaydi."""
    if not running(home):
        raise BotError("Бот не запущен.")
    (home / "data" / "quit").write_text("quit\n")
    end = time.time() + wait
    while time.time() < end:
        if not running(home):
            return "Бот выключен. Стопы и цели открытых позиций остаются у брокера."
        time.sleep(0.3)
    raise BotError("Бот заканчивает текущую проверку и выключится сам в течение пары минут.")


def restart(home: Path) -> str:
    if running(home):
        quit(home)
    start(home)
    return "Бот перезапущен с новыми настройками."


def kill(home: Path) -> str:
    if not running(home):
        raise BotError("Бот не запущен.")
    try:
        pid = int((home / "data" / "bot.pid").read_text())
    except (OSError, ValueError):
        raise BotError("Процесс бота не найден. Закройте его через диспетчер задач.") from None
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        os.kill(pid, signal.SIGTERM)
    return "Бот завершён принудительно. Стопы и цели открытых позиций остаются у брокера."
