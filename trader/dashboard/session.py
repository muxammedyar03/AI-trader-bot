"""Ilovaning MT5 ulanishi: bitta, umumiy, navbat bilan. Order yubormaydi.

MUHIM: ko'prik (mt5linux) orqali mt5.shutdown() CHAQIRILMAYDI. Ko'prikdagi MT5 moduli bot bilan umumiy,
shutdown botning ulanishini ham uzib qo'yardi. O'rniga faqat o'z tarmoq ulanishimiz yopiladi.
"""
from __future__ import annotations

import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

from ..broker import Broker, BrokerError, bridge_reachable, connect


class Busy(BrokerError):
    pass


class NotReady(BrokerError):
    def __init__(self, state: str, message: str):
        super().__init__(message)
        self.state = state


def terminal_running() -> bool:
    """terminal64.exe ochiqmi. Yopiq bo'lsa tekshiruv MT5 ni o'zi ochib yubormasligi kerak."""
    try:
        if sys.platform == "win32":
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq terminal64.exe", "/NH"], capture_output=True,
                                 text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW).stdout
            return "terminal64.exe" in out.lower()
        for p in Path("/proc").glob("[0-9]*/cmdline"):
            try:
                if b"terminal64.exe" in p.read_bytes().split(b"\0", 1)[0].lower():
                    return True
            except OSError:
                continue
        return False
    except Exception:  # noqa: BLE001
        return True


class Session:
    def __init__(self, connect_fn=connect, running_fn=terminal_running, reach_fn=bridge_reachable):
        self._connect, self._running, self._reach = connect_fn, running_fn, reach_fn
        self._mu, self._mt5, self._key = threading.RLock(), None, None

    def _open(self, cfg):
        if cfg.broker.backend == "native":
            if not self._running():
                raise NotReady("terminal_closed", "MetaTrader 5 не открыт")
        elif not self._reach(cfg):  # mt5linux ulanishni 60 soniya urinadi
            raise NotReady("bridge_down", "Мост к MetaTrader 5 не запущен")
        return self._connect(cfg)

    def drop(self) -> None:
        mt5, self._mt5 = self._mt5, None
        if mt5 is None:
            return
        try:
            if self._key and self._key[0] == "native":
                mt5.shutdown()
            else:
                mt5._container._ContainerManager__conn.close()
        except Exception:  # noqa: BLE001
            pass

    @contextmanager
    def use(self, cfg, wait: float = 120):
        if not self._mu.acquire(timeout=wait):
            raise Busy("MetaTrader 5 занят другой операцией")
        try:
            key = (cfg.broker.backend, cfg.broker.host, cfg.broker.port, cfg.broker.terminal)
            if key != self._key:
                self.drop()
            self._key = key
            try:
                alive = self._mt5 is not None and self._mt5.terminal_info() is not None
            except Exception:  # noqa: BLE001
                alive = False
            if not alive:
                self.drop()
                self._mt5 = self._open(cfg)
            try:
                yield Broker(cfg, self._mt5)
            except BrokerError:
                raise
            except Exception:
                self.drop()  # tarmoq uzilgan bo'lishi mumkin: keyingi safar qaytadan ulanadi
                raise
        finally:
            self._mu.release()
