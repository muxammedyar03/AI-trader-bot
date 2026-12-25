"""Sozlamalar. Noma'lum yoki xavfli qiymat bo'lsa bot ishga tushmaydi."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

FROZEN = getattr(sys, "frozen", False)
# ROOT: kod va tayyor resurslar (skills). HOME: foydalanuvchi ma'lumotlari (config, .env, data, STOP).
ROOT = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent.parent


def _home() -> Path:
    if v := os.environ.get("TRADER_HOME"):
        return Path(v).expanduser()
    if not FROZEN:
        return ROOT
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home()) / "AITrader"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "ai-trader"


HOME = _home()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BrokerCfg(Strict):
    backend: Literal["mt5linux", "native"] = "mt5linux"
    host: str = "127.0.0.1"
    port: int = 18812
    magic: int = Field(gt=0)
    deviation_points: int = Field(20, ge=0)
    server_utc_offset: int = 2
    terminal: str = ""   # terminal64.exe yo'li (bir nechta MT5 bo'lsa); bo'sh = avtomatik


Kind = Literal["forex", "metal", "crypto", "stock", "index", "energy", "other"]


class SymbolCfg(Strict):
    name: str
    currencies: list[str]
    kind: Kind = "forex"


class RiskCfg(Strict):
    capital_cap: float = Field(gt=0)
    risk_per_trade_pct: float = Field(1.0, gt=0, le=2)
    daily_loss_pct: float = Field(2.0, gt=0, le=5)
    max_drawdown_pct: float = Field(10.0, gt=0, le=30)
    max_trades_per_day: int = Field(3, ge=1, le=10)
    max_open_positions: int = Field(2, ge=1, le=5)
    min_rr: float = Field(2.0, ge=1)
    max_spread_to_stop_pct: float = Field(12, gt=0, le=50)
    max_margin_pct: float = Field(50, gt=0, le=100)
    max_hold_days: float = Field(5, gt=0)


class TrendParams(Strict):
    adx_min: float = Field(18, ge=5, le=50)
    touch_bars: int = Field(3, ge=1, le=10)
    stop_buffer_atr: float = Field(0.2, ge=0, le=1)


class RangeParams(Strict):
    bars: int = Field(48, ge=20, le=150)
    adx_max: float = Field(20, ge=5, le=40)
    width_atr: float = Field(4, ge=2, le=10)
    edge_pct: float = Field(15, ge=5, le=35)
    rsi: float = Field(45, ge=20, le=50)
    stop_buffer_atr: float = Field(0.3, ge=0, le=1)


class BreakoutParams(Strict):
    bars: int = Field(24, ge=10, le=120)
    bar_atr: float = Field(1.2, ge=0.5, le=3)
    stop_atr: float = Field(1.5, ge=1, le=2.5)


class StrategyParams(Strict):
    trend_pullback: TrendParams = TrendParams()
    range_reversal: RangeParams = RangeParams()
    breakout: BreakoutParams = BreakoutParams()


class NewsCfg(Strict):
    enabled: bool = True
    block_minutes: int = 60
    url: str


class ClaudeCfg(Strict):
    model: str
    max_tokens: int = 4000
    max_calls_per_day: int = Field(20, ge=1)


class LiveGate(Strict):
    min_demo_days: int = 14
    min_demo_trades: int = 20


class Config(Strict):
    mode: Literal["demo", "live"] = "demo"
    broker: BrokerCfg
    symbols: list[SymbolCfg] = Field(min_length=1)
    schedule_utc: list[str] = Field(min_length=1)
    risk: RiskCfg
    strategies: dict[Literal["trend_pullback", "range_reversal", "breakout"], bool]
    strategy_params: StrategyParams = StrategyParams()
    news: NewsCfg
    claude: ClaudeCfg
    live_gate: LiveGate = LiveGate()

    @field_validator("schedule_utc")
    @classmethod
    def _times(cls, v: list[str]) -> list[str]:
        for t in v:
            h, m = map(int, t.split(":"))
            if not (0 <= h < 24 and 0 <= m < 60):
                raise ValueError(f"неверное время: {t}")
        return sorted(v)


def bootstrap(home: Path | None = None, root: Path | None = None) -> None:
    """Birinchi ishga tushishda HOME papkasini va boshlang'ich fayllarni yaratadi (mavjudini o'zgartirmaydi)."""
    home, root = home or HOME, root or ROOT
    (home / "data").mkdir(parents=True, exist_ok=True)
    if home.resolve() == root.resolve():
        return
    cfg = home / "config.yaml"
    if not cfg.exists():
        src = root / "config.default.yaml"
        text = (src if src.exists() else root / "config.yaml").read_text(encoding="utf-8")
        if sys.platform != "win32":
            text = text.replace("backend: native", "backend: mt5linux")
        cfg.write_text(text, encoding="utf-8")
    env = home / ".env"
    if not env.exists() and (root / ".env.example").exists():
        shutil.copyfile(root / ".env.example", env)
        if sys.platform != "win32":
            env.chmod(0o600)


def load(path: Path | None = None) -> Config:
    return Config.model_validate(yaml.safe_load((path or HOME / "config.yaml").read_text(encoding="utf-8")))


HEADER = """# Файл создан приложением AI Trader. Менять настройки удобнее в самом приложении.
# mode: demo = ордера только на демо-счёте. live = реальные деньги (README, раздел «Реальный счёт»).
# Предыдущая версия этого файла: config.yaml.bak
"""


def save(cfg: Config, path: Path) -> None:
    """Sozlamani atomar yozadi. Eski fayl .bak bo'lib qoladi."""
    text = HEADER + yaml.safe_dump(cfg.model_dump(), allow_unicode=True, sort_keys=False)
    if path.exists():
        shutil.copyfile(path, path.with_suffix(".yaml.bak"))
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
