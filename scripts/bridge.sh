#!/usr/bin/env bash
# MT5 ko'prigi. Faqat shu kompyuterdan ulanish mumkin (127.0.0.1): bu manzilni o'zgartirmang.
set -euo pipefail
export WINEPREFIX="${MT5_WINEPREFIX:-$HOME/.mt5}"
exec wine "$(dirname "$(readlink -f "$0")")/../vendor/mt5server.exe" --host 127.0.0.1 --port 18812
