# -*- mode: python ; coding: utf-8 -*-
# Ishga tushirish: pyinstaller packaging/aitrader.spec --noconfirm   (loyiha ildizidan)
import os
import sys

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
datas = [
    (os.path.join(ROOT, "skills"), "skills"),
    (os.path.join(ROOT, "packaging", "config.default.yaml"), "."),
    (os.path.join(ROOT, ".env.example"), "."),
    (os.path.join(ROOT, "trader", "dashboard", "static"), os.path.join("trader", "dashboard", "static")),
]
datas += copy_metadata("anthropic")
hidden = collect_submodules("anthropic") + collect_submodules("mt5linux") + collect_submodules("rpyc")
if sys.platform == "win32":
    hidden += ["MetaTrader5"]

a = Analysis([os.path.join(ROOT, "packaging", "entry.py")], pathex=[ROOT], datas=datas, hiddenimports=hidden,
             excludes=["tkinter", "pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AITrader", console=(sys.platform != "win32"),
          icon=os.path.join(ROOT, "packaging", "icon.ico") if sys.platform == "win32" else None)
coll = COLLECT(exe, a.binaries, a.datas, name="AITrader")
