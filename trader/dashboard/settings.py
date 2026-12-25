"""Ilovadan sozlamalarni o'zgartirish. Faqat ruxsat etilgan maydonlar; chegaralarni config.py tekshiradi.

mode, live_gate, magic va host bu yerda ATAYLAB yo'q: real savdo faqat faylda, qo'lda yoqiladi.
"""
from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError

from .. import config

TOP = ("symbols", "schedule_utc", "strategies", "strategy_params")
RISK = ("capital_cap", "risk_per_trade_pct", "daily_loss_pct", "max_trades_per_day", "max_open_positions")
MODELS = ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
LABEL = {
    "capital_cap": "Капитал для расчёта", "risk_per_trade_pct": "Риск на сделку", "daily_loss_pct": "Дневной лимит убытка",
    "max_trades_per_day": "Сделок в день", "max_open_positions": "Открытых позиций", "symbols": "Инструменты",
    "schedule_utc": "Время проверок", "adx_min": "Сила тренда", "adx_max": "Сила тренда", "touch_bars": "Свежесть отката",
    "stop_buffer_atr": "Запас стопа", "bars": "Длина диапазона", "width_atr": "Ширина диапазона",
    "edge_pct": "Близость к границе", "rsi": "RSI", "bar_atr": "Размер бара", "stop_atr": "Расстояние до стопа",
}


class SettingsError(ValueError):
    pass


def explain(e: ValidationError) -> str:
    x = e.errors()[0]
    name = next((LABEL[p] for p in reversed(x["loc"]) if p in LABEL), ".".join(map(str, x["loc"])))
    ctx = x.get("ctx") or {}
    what = {"greater_than_equal": f"не меньше {ctx.get('ge')}", "greater_than": f"больше {ctx.get('gt')}",
            "less_than_equal": f"не больше {ctx.get('le')}", "too_short": "нужен хотя бы один пункт"}.get(x["type"])
    return f"{name}: {what or 'неверное значение'}"


def draft(cfg: config.Config, body: dict) -> config.Config:
    """Joriy sozlama + o'zgarishlar = yangi, to'liq tekshirilgan sozlama."""
    d = cfg.model_dump()
    for k, v in body.items():
        if k in TOP:
            d[k] = v
        elif k == "risk" and isinstance(v, dict) and set(v) <= set(RISK):
            d["risk"].update(v)
        elif k == "model" and v in MODELS:
            d["claude"]["model"] = v
        elif k == "terminal" and isinstance(v, str):
            from .launch import find_terminals
            if v and v not in find_terminals():
                raise SettingsError("Такого терминала нет на компьютере.")
            d["broker"]["terminal"] = v
        else:
            raise SettingsError("Эту настройку нельзя изменить в приложении.")
    try:
        new = config.Config.model_validate(d)
    except ValidationError as e:
        raise SettingsError(explain(e)) from None
    except (ValueError, TypeError, AttributeError):
        raise SettingsError("Неверное значение.") from None
    if new.risk.risk_per_trade_pct > new.risk.daily_loss_pct:
        raise SettingsError("Риск на сделку не может быть больше дневного лимита убытка.")
    names = [s.name for s in new.symbols]
    if len(set(names)) != len(names):
        raise SettingsError("Инструмент добавлен дважды.")
    if len(names) > 40:
        raise SettingsError("Не больше 40 инструментов.")
    return new


def apply(path: Path, body: dict) -> config.Config:
    new = draft(config.load(path), body)
    config.save(new, path)
    return new
