from __future__ import annotations

import argparse
import logging
import os
import sys

from dotenv import load_dotenv

from . import backtest, control, lock, notify
from .brain import Brain
from .broker import Broker, BrokerError
from .config import HOME, bootstrap, load
from .engine import STOP_FILE, Engine, live_blockers, run_forever
from .news import News
from .store import Store
from .strategies import features


def doctor(cfg, store) -> int:
    b, bad = Broker(cfg), 0
    a = b.account()
    print(f"Hisob {a.login} | {a.server} | {'DEMO' if b.is_demo() else 'REAL'} | {a.equity:.2f} {a.currency} | "
          f"rejim: {cfg.mode}")
    print("Savdo:", b.ready() or "tayyor")
    print("Yangiliklar:", "ulandi" if News(cfg.news).upcoming(["USD"]) is not None else "OLINMADI (bitim ochilmaydi)")
    for x in live_blockers(cfg, store, int(a.login)):
        print("LIVE to'siq:", x)
    cap = min(cfg.risk.capital_cap, a.equity)
    print(f"\nHisob-kitob kapitali {cap:.2f}, bitimga xavf {cap * cfg.risk.risk_per_trade_pct / 100:.2f}")
    print(f"{'instrument':<12}{'min lot':>8}{'odatiy stop zarari':>20}{'kerakli kapital':>17}{'spred/stop':>12}")
    for s in cfg.symbols:
        try:
            i, t, f = b.info(s.name), b.tick(s.name), features(b.bars(s.name))
            d = 1.5 * f.atr.iloc[-1]
            loss = b.loss(s.name, "buy", i.volume_min, t.ask, t.ask - d)
            need = loss / (cfg.risk.risk_per_trade_pct / 100)
            print(f"{s.name:<12}{i.volume_min:>8}{loss:>20.2f}{need:>17.0f}{100 * (t.ask - t.bid) / d:>11.0f}%"
                  f"  {'ok' if need <= cap else 'KAPITAL YETMAYDI'}")
        except BrokerError as e:
            bad += 1
            print(f"{s.name:<12} XATO: {e}")
    return bool(bad)


def main() -> int:
    ap = argparse.ArgumentParser(prog="trader")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="ulanish, instrument va kapitalni tekshirish (order yubormaydi)")
    bt = sub.add_parser("backtest", help="strategiyalarni tarixda sinash")
    bt.add_argument("--bars", type=int, default=20000)
    sub.add_parser("once", help="bitta tekshiruv")
    sub.add_parser("run", help="doimiy ishlash")
    sub.add_parser("status")
    sub.add_parser("review", help="Claude bilan so'nggi bitimlar tahlili")
    st = sub.add_parser("stop", help="yangi bitimlarni to'xtatish")
    st.add_argument("--close", action="store_true", help="bot pozitsiyalarini ham yopish")
    sub.add_parser("resume", help="STOP va to'xtash holatini olib tashlash")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    bootstrap()
    load_dotenv(HOME / ".env")
    cfg = load()
    store = Store(HOME / "data" / "trader.db")

    def engine() -> Engine:
        b = Broker(cfg)
        login = int(b.account().login)
        if cfg.mode == "demo" and not b.is_demo():
            raise BrokerError("config demo, lekin terminal REAL hisobda")
        if cfg.mode == "live":
            if b.is_demo():
                raise BrokerError("config live, lekin terminal DEMO hisobda")
            if x := live_blockers(cfg, store, login):
                raise BrokerError("live yopiq: " + "; ".join(x))
        return Engine(cfg, b, store, Brain(cfg.claude, store), News(cfg.news))

    if args.cmd == "doctor":
        return doctor(cfg, store)
    if args.cmd == "backtest":
        import pandas as pd
        b, parts = Broker(cfg), []
        for s in cfg.symbols:
            i = b.info(s.name)
            sp = max(i.spread, 1) * i.point
            df = b.bars(s.name, args.bars)
            print(f"{s.name}: {len(df)} sham, {df.time.iloc[0]:%Y-%m-%d} dan, spred {sp:.5g}")
            parts.append(backtest.run(df, s.name, cfg, sp))
        print("\n" + backtest.report(pd.concat(parts)))
    elif args.cmd in ("once", "run"):
        held = lock.acquire(HOME / "data" / "lock")  # jarayon tugaguncha ushlab turiladi
        if held is None:
            print("Bot allaqachon ishlayapti.")
            return 1
        (HOME / "data" / "bot.pid").write_text(str(os.getpid()))
        if args.cmd == "once":
            engine().cycle()
        else:
            engine()  # sozlama xatosi darhol ko'rinsin
            notify.send(f"▶️ AI trader ishga tushdi: {cfg.mode.upper()}")
            run_forever(cfg, engine)
    elif args.cmd == "status":
        for k in ("day", "halted", "day_start", "peak", "trades_today", "calls_today", "tok_in", "tok_out"):
            print(f"{k:<13}{store.get(k)}")
        print("STOP fayli:", STOP_FILE.exists(), "| demo (kun, yopilgan bitim):", store.demo_record())
        for t in store.rows("SELECT * FROM trades ORDER BY opened DESC LIMIT 10"):
            print(t["opened"][:16], t["mode"], t["symbol"], t["side"], t["strategy"], t["profit"])
    elif args.cmd == "review":
        tr = store.rows("SELECT * FROM trades WHERE closed IS NOT NULL ORDER BY closed DESC LIMIT 30")
        text = Brain(cfg.claude, store).weekly_review({"trades": tr}) if tr else "Yopilgan bitim yo'q."
        print(text)
    elif args.cmd == "stop":
        control.stop()
        print("Yangi bitimlar to'xtatildi. Mavjud pozitsiyalarda stoplar turibdi.")
        if args.close:
            Engine(cfg, Broker(cfg), store, None, None).flatten("qo'lda to'xtatish")
    elif args.cmd == "resume":
        if msg := control.resume(store):
            print(msg)
    return 0


def run_cli() -> None:
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except (BrokerError, OSError) as e:  # TimeoutError ham shu yerda
        print(f"XATO: {e}\nMT5 terminal va ko'prik (mt5server) ishlayotganini tekshiring.")
        sys.exit(1)


if __name__ == "__main__":
    run_cli()
