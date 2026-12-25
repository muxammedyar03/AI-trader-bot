"""Bitta tugma bilan ishga tushirish: terminal, ko'prik, ulanish, demo tekshiruvi, bot."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from .. import config
from ..broker import BrokerError, bridge_reachable
from . import botproc, envfile
from .session import NotReady, Session, terminal_running

BRIDGE_API = "https://api.github.com/repos/lucas-campagna/mt5linux/releases?per_page=30"
BRIDGE_URL = "https://github.com/lucas-campagna/mt5linux/releases/download/"
WIN = sys.platform == "win32"


class StepError(RuntimeError):
    def __init__(self, message: str, action: str = ""):
        super().__init__(message)
        self.action = action  # interfeysdagi yordam tugmasi


def prefixes() -> list[Path]:
    env = os.environ.get("MT5_WINEPREFIX")
    return [Path(p).expanduser() for p in ([env] if env else []) + ["~/.mt5", "~/.wine"]]


def find_terminals() -> list[str]:
    if WIN:
        roots = [Path(v) for k in ("ProgramFiles", "ProgramFiles(x86)") if (v := os.environ.get(k))]
        if v := os.environ.get("LOCALAPPDATA"):
            roots.append(Path(v) / "Programs")
    else:
        roots = [d for p in prefixes() for d in sorted((p / "drive_c").glob("Program Files*"))]
    out: list[str] = []
    for r in roots:
        out += [str(p) for p in sorted(r.glob("*/terminal64.exe")) if str(p) not in out]
    return out


def wine_env(terminal: str) -> dict:
    prefix = terminal.split("/drive_c/", 1)[0] if "/drive_c/" in terminal else ""
    return {**os.environ, **({"WINEPREFIX": prefix} if prefix else {}), "WINEDEBUG": "-all"}


def _spawn(cmd: list[str], log: Path, env: dict | None = None) -> None:
    flags = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if WIN
             else {"start_new_session": True})
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "wb") as out:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, **flags)


def open_terminal(path: str, home: Path) -> None:
    if WIN:
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        if not shutil.which("wine"):
            raise StepError("Не найден Wine. Установите его: sudo apt install wine")
        _spawn(["wine", path], home / "data" / "terminal.log", wine_env(path))


def bridge_file(home: Path) -> Path | None:
    for d in (home / "vendor", config.ROOT / "vendor"):
        if (d / "mt5server.exe").is_file():
            return d / "mt5server.exe"
    return None


def _get(url: str, timeout: float = 30):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ai-trader"}), timeout=timeout)


def download_bridge(home: Path, get=_get) -> None:
    """Rasmiy relizdan yuklaydi va GitHub ko'rsatgan SHA-256 bilan solishtiradi. Mos kelmasa saqlanmaydi."""
    try:
        with get(BRIDGE_API) as r:
            rel = json.loads(r.read())
    except (OSError, ValueError):
        raise StepError("Не удалось получить список файлов с GitHub. Проверьте интернет.", "bridge") from None
    a = next((a for x in rel if not x.get("draft") and not x.get("prerelease")
              for a in x["assets"] if a["name"] == "mt5server.exe"), None)
    if not a or not str(a.get("digest") or "").startswith("sha256:") or not a["browser_download_url"].startswith(BRIDGE_URL):
        raise StepError("В официальном репозитории нет mt5server.exe с контрольной суммой. "
                        f"Положите файл вручную в папку {home / 'vendor'}")
    dst = home / "vendor" / "mt5server.exe"
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dst.parent)
    h = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as f, get(a["browser_download_url"], 120) as r:
            while chunk := r.read(1 << 18):
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != a["digest"].split(":", 1)[1].lower():
            raise StepError("Контрольная сумма файла не совпала, файл удалён.", "bridge")
        os.replace(tmp, dst)
    except OSError:
        raise StepError("Загрузка прервалась. Попробуйте ещё раз.", "bridge") from None
    finally:
        Path(tmp).unlink(missing_ok=True)


def start_bridge(cfg, home: Path, terminal: str) -> None:
    exe = bridge_file(home)
    if exe is None:
        raise StepError("Нужен файл моста mt5server.exe: через него приложение общается с MetaTrader 5 в Wine.", "bridge")
    if not shutil.which("wine"):
        raise StepError("Не найден Wine. Установите его: sudo apt install wine")
    # Faqat 127.0.0.1: aks holda tarmoqdagi har kim parolsiz order bera oladi
    _spawn(["wine", str(exe), "--host", "127.0.0.1", "--port", str(cfg.broker.port)], home / "data" / "bridge.log",
           wine_env(terminal))


STEPS = (("terminal", "MetaTrader 5 открыт"), ("bridge", "Мост к MetaTrader 5 работает"),
         ("connect", "Связь со счётом есть"), ("ready", "Демо-счёт, алготрейдинг включён"),
         ("key", "Ключ Claude задан"), ("bot", "Бот запущен"))


class Launcher:
    """Qadamlarni ketma-ket bajaradi. Birinchi muammoda to'xtaydi va nima qilish kerakligini aytadi."""

    def __init__(self, home: Path, load, session: Session, *, running=terminal_running, reach=bridge_reachable,
                 opener=open_terminal, bridge=start_bridge, start_bot=botproc.start, wait: float = 60, win: bool = WIN):
        self.home, self.load, self.session = home, load, session
        self._running, self._reach, self._opener, self._start_bridge = running, reach, opener, bridge
        self._start_bot, self._wait, self._win = start_bot, wait, win
        self._mu, self._busy = threading.Lock(), False
        self._steps: list[dict] = []

    def state(self) -> dict:
        with self._mu:
            return {"busy": self._busy, "steps": [dict(s) for s in self._steps]}

    def start(self, with_bot: bool = True) -> dict:
        with self._mu:
            if not self._busy:
                self._busy = True
                skip = ({"bridge"} if self._win else set()) | (set() if with_bot else {"key", "bot"})
                self._steps = [{"id": i, "title": t, "status": "wait", "message": "", "action": ""}
                               for i, t in STEPS if i not in skip]
                threading.Thread(target=self._run, daemon=True).start()
        return self.state()

    def _mark(self, i: int, **kw) -> None:
        with self._mu:
            self._steps[i].update(kw)

    def _run(self) -> None:
        try:
            for i, s in enumerate(self._steps):
                self._mark(i, status="run")
                try:
                    getattr(self, "step_" + s["id"])()
                    self._mark(i, status="ok")
                except (StepError, BrokerError, botproc.BotError) as e:
                    return self._mark(i, status="fail", message=str(e), action=getattr(e, "action", ""))
                except Exception as e:  # noqa: BLE001
                    return self._mark(i, status="fail", message=f"Неожиданная ошибка: {type(e).__name__}: {str(e)[:120]}")
        finally:
            with self._mu:
                self._busy = False

    def _until(self, ok, seconds: float) -> bool:
        end = time.time() + seconds
        while time.time() < end:
            if ok():
                return True
            time.sleep(0.5)
        return ok()

    def _path(self) -> str:
        cfg, found = self.load(), find_terminals()
        if cfg.broker.terminal:
            return cfg.broker.terminal
        if len(found) > 1:
            raise StepError("На компьютере несколько MetaTrader 5. Выберите нужный.", "pick")
        return found[0] if found else ""

    def step_terminal(self) -> None:
        if self._running():
            return
        path = self._path()
        if not path:
            raise StepError("MetaTrader 5 не найден. Установите его с сайта вашего брокера и войдите в демо-счёт.")
        self._opener(path, self.home)
        if not self._until(self._running, self._wait):
            raise StepError("MetaTrader 5 не открылся. Откройте его вручную и повторите.")
        time.sleep(min(5, self._wait / 10))  # terminal serverga ulanib olsin

    def step_bridge(self) -> None:
        cfg = self.load()
        if self._reach(cfg):
            return
        found = find_terminals()
        one_prefix = len({p.split("/drive_c/", 1)[0] for p in found}) == 1  # ko'prikka faqat Wine prefiksi muhim
        self._start_bridge(cfg, self.home, cfg.broker.terminal or (found[0] if one_prefix else self._path()))
        if not self._until(lambda: self._reach(cfg), self._wait):
            raise StepError(f"Мост не запустился. Подробности в файле {self.home / 'data' / 'bridge.log'}")

    def step_connect(self) -> None:
        err: list[str] = [""]

        def ok() -> bool:
            try:
                with self.session.use(self.load()) as b:
                    b.account()
                return True
            except Exception as e:  # noqa: BLE001
                err[0] = str(e)[:160]
                return False
        if not self._until(ok, self._wait):
            raise StepError(f"MetaTrader 5 открыт, но не отвечает. Войдите в счёт: Файл → Войти в торговый счёт. ({err[0]})")

    def step_ready(self) -> None:
        cfg = self.load()
        with self.session.use(cfg) as b:
            if cfg.mode == "demo" and not b.is_demo():
                raise StepError("В MetaTrader 5 открыт реальный счёт. Войдите в демо-счёт: Файл → Войти в торговый счёт.")
            if why := b.ready():
                raise StepError(f"Пока нельзя торговать: {why}.", "algo")

    def step_key(self) -> None:
        if not (envfile.status(self.home / ".env")["ANTHROPIC_API_KEY"] or os.environ.get("ANTHROPIC_API_KEY")):
            raise StepError("Добавьте ключ Claude в настройках.", "key")

    def step_bot(self) -> None:
        if not botproc.running(self.home):
            self._start_bot(self.home)
