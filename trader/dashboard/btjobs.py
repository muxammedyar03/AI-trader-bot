"""Ilovadagi backtest: orqa oqimda ishlaydi, tarix keshlanadi, natijalar saqlanadi."""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .. import backtest
from ..broker import BrokerError
from .session import Session

KEEP = 30
FRESH = 12 * 3600


class BtError(RuntimeError):
    pass


class Bars:
    """H1 tarix keshi (data/bars). MT5 yopiq bo'lsa oxirgi saqlangan tarix ishlatiladi."""

    def __init__(self, home: Path, session: Session):
        self.dir, self.session = home / "data" / "bars", session

    def _file(self, name: str) -> Path:
        return self.dir / (re.sub(r"[^A-Za-z0-9._-]", "_", name) + ".npz")

    def _read(self, p: Path):
        try:
            with np.load(p, allow_pickle=False) as z:
                df = pd.DataFrame({k: z[k] for k in ("open", "high", "low", "close")})
                df.insert(0, "time", pd.to_datetime(z["time"], unit="s"))
                return df, float(z["spread"]), str(z["name"])
        except (OSError, ValueError, KeyError):
            return None

    def get(self, cfg, name: str):
        p = self._file(name)
        old = self._read(p) if p.exists() else None
        if old and old[2] != name:
            old = None
        if old and time.time() - p.stat().st_mtime < FRESH:
            return old[0], old[1]
        try:
            with self.session.use(cfg) as b:
                i, df = b.info(name), None
                for n in (20000, 10000, 5000):
                    try:
                        df = b.bars(name, n)
                        break
                    except BrokerError:
                        if n == 5000:
                            raise
                spread = float(max(i.spread, 1) * i.point)
        except Exception as e:
            if old:
                return old[0], old[1]
            raise BtError(f"{name}: нет истории ({str(e)[:120]})") from None
        self.dir.mkdir(parents=True, exist_ok=True)
        t = ((df.time - pd.Timestamp(0)) // pd.Timedelta(seconds=1)).to_numpy(dtype="int64")
        np.savez_compressed(p, time=t, spread=spread, name=name,
                            **{k: df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")})
        return df[["time", "open", "high", "low", "close"]], spread


class Jobs:
    def __init__(self, home: Path, session: Session):
        self.home, self.bars = home, Bars(home, session)
        self.file = home / "data" / "backtests.json"
        self._mu, self._stop = threading.Lock(), threading.Event()
        self._st: dict = {"running": False, "progress": 0, "now": "", "error": ""}

    def _load(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            return {"runs": list(d["runs"]), "tried": list(d["tried"])}
        except (OSError, ValueError, KeyError, TypeError):
            return {"runs": [], "tried": []}

    def state(self) -> dict:
        with self._mu:
            return {**self._st, "runs": [{k: r[k] for k in ("id", "at", "days", "symbols", "strategies", "result")}
                                         | {"result": {k: r["result"][k] for k in ("verdict", "all")}}
                                         for r in self._load()["runs"]]}

    def result(self, rid: str) -> dict:
        with self._mu:
            r = next((r for r in self._load()["runs"] if r["id"] == rid), None)
        if not r:
            raise BtError("Результат не найден.")
        return r

    def start(self, cfg, symbols: list[str], days: int) -> dict:
        if not symbols:
            raise BtError("Выберите хотя бы один инструмент.")
        if not any(cfg.strategies.values()):
            raise BtError("Включите хотя бы одну стратегию.")
        with self._mu:
            if self._st["running"]:
                raise BtError("Проверка уже идёт.")
            self._stop.clear()
            self._st = {"running": True, "progress": 0, "now": symbols[0], "error": ""}
        threading.Thread(target=self._run, args=(cfg, symbols, days), daemon=True).start()
        return self.state()

    def cancel(self) -> None:
        self._stop.set()

    def _run(self, cfg, symbols: list[str], days: int) -> None:
        err, parts, skipped = "", [], []
        try:
            for i, name in enumerate(symbols):
                def tick(share: float, i=i, name=name) -> None:
                    if self._stop.is_set():
                        raise backtest.Cancelled
                    with self._mu:
                        self._st.update(progress=round(100 * (i + share) / len(symbols)), now=name)
                tick(0)
                try:
                    df, spread = self.bars.get(cfg, name)
                except BtError as e:
                    skipped.append(str(e))
                    continue
                since = df.time.iloc[-1] - pd.Timedelta(days=days)
                parts.append(backtest.run(df, name, cfg, spread, since, tick))
            if not parts:
                raise BtError("Нет истории ни по одному инструменту. Откройте MetaTrader 5 и повторите.")
            t = pd.concat([p for p in parts if len(p)] or parts[:1], ignore_index=True)
            self._save(cfg, symbols, days, t, skipped)
        except backtest.Cancelled:
            err = "Проверка остановлена."
        except BtError as e:
            err = str(e)
        except Exception as e:  # noqa: BLE001
            err = f"Ошибка проверки: {type(e).__name__}: {str(e)[:120]}"
        with self._mu:
            self._st = {"running": False, "progress": 100, "now": "", "error": err}

    def _save(self, cfg, symbols, days, t, skipped) -> None:
        params = cfg.strategy_params.model_dump()
        on = sorted(k for k, v in cfg.strategies.items() if v)
        sig = json.dumps([on, {k: params[k] for k in on}], sort_keys=True)
        with self._mu:
            d = self._load()
            if sig not in d["tried"]:
                d["tried"].append(sig)
            now = datetime.now(timezone.utc)
            run = {"id": now.strftime("%Y%m%d%H%M%S%f"), "at": now.isoformat(), "days": days, "symbols": symbols,
                   "strategies": dict(cfg.strategies), "params": params, "skipped": skipped,
                   "result": backtest.analyze(t, len(d["tried"]))}
            d["runs"] = [run, *d["runs"]][:KEEP]
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.file)
