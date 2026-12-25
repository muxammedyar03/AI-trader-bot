"""Botni boshqarish: CLI va dashboard bir xil mantiqdan foydalanadi."""
from __future__ import annotations

from . import engine


def stop() -> None:
    engine.STOP_FILE.write_text("stop\n")


def resume(store) -> str:
    """STOP va to'xtash holatini olib tashlaydi. Kunlik limit urilgan bo'lsa, xabar qaytaradi."""
    msg = ""
    if store.get("halted") == "daily":
        msg = "Сегодня достигнут дневной лимит убытка: торговля сама возобновится завтра (в 00:00 UTC)."
    else:
        store.set("halted", "")
        store.set("peak", 0)  # cho'qqi hozirgi balansdan qayta olinadi; kunlik limit saqlanadi
    engine.STOP_FILE.unlink(missing_ok=True)
    return msg
