#!/usr/bin/env bash
# dist/AITrader dan .deb paket yig'adi: bash packaging/deb.sh 1.0.0
set -euo pipefail
cd "$(dirname "$0")/.."
ver="$1"; root=build/deb
rm -rf "$root"; mkdir -p "$root/DEBIAN" "$root/opt" "$root/usr/bin" "$root/usr/share/applications" "$root/usr/share/icons/hicolor/256x256/apps"
cp -r dist/AITrader "$root/opt/ai-trader"
ln -s /opt/ai-trader/AITrader "$root/usr/bin/ai-trader"
cp packaging/icon.png "$root/usr/share/icons/hicolor/256x256/apps/ai-trader.png"
cat > "$root/usr/share/applications/ai-trader.desktop" <<D
[Desktop Entry]
Type=Application
Name=AI Trader
Comment=Торговый бот для MetaTrader 5 (демо-счёт)
Exec=/opt/ai-trader/AITrader
Icon=ai-trader
Terminal=false
Categories=Office;Finance;
D
cat > "$root/DEBIAN/control" <<D
Package: ai-trader
Version: $ver
Architecture: amd64
Maintainer: muxammedyar03 <noreply@github.com>
Recommends: wine
Section: misc
Priority: optional
Description: AI Trader: торговый бот для MetaTrader 5
D
dpkg-deb --root-owner-group --build "$root" "ai-trader_${ver}_amd64.deb"
