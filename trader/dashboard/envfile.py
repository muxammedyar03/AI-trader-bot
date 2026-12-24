"""Kalitlarni .env ga yozish. Qiymatlar hech qachon qaytarilmaydi va log qilinmaydi."""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

# Faqat shu kalitlar o'zgartiriladi. LIVE_CONFIRM_ACCOUNT ataylab yo'q: real savdo ruxsatini ilova bermaydi.
FIELDS = {
    "ANTHROPIC_API_KEY": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "TELEGRAM_BOT_TOKEN": re.compile(r"\d{6,12}:[A-Za-z0-9_\-]{30,}"),
    "TELEGRAM_CHAT_ID": re.compile(r"-?\d{3,20}|@[A-Za-z][A-Za-z0-9_]{4,31}"),
}


class EnvError(ValueError):
    pass


def _parse(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def status(path: Path) -> dict[str, bool]:
    vals = _parse(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {k: bool(vals.get(k)) for k in FIELDS}


def update(path: Path, values: dict[str, str | None]) -> list[str]:
    """values: nom -> yangi qiymat; None = o'chirish; bo'sh satr = o'zgartirmaslik. O'zgargan nomlarni qaytaradi."""
    changes: dict[str, str] = {}
    for name, val in values.items():
        if name not in FIELDS:
            raise EnvError(f"{name} ni ilova orqali o'zgartirib bo'lmaydi")
        if val is None:
            changes[name] = ""
            continue
        val = val.strip()
        if not val:
            continue
        if not FIELDS[name].fullmatch(val):
            raise EnvError(f"{name} formati noto'g'ri")
        changes[name] = val
    if not changes:
        return []
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    left = dict(changes)
    for i, line in enumerate(lines):
        k = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and k in left:
            lines[i] = f"{k}={left.pop(k)}"
    lines += [f"{k}={v}" for k, v in left.items()]
    _write(path, "\n".join(lines) + "\n")
    return list(changes)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.")
    try:
        if sys.platform != "win32":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
