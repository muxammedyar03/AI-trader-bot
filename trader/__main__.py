from __future__ import annotations

import argparse
import logging
import os
import sys

from dotenv import load_dotenv

from . import backtest, control, lock, notify, symbols
from .brain import Brain
from .broker import Broker, BrokerError
from .config import HOME, bootstrap, load
from .engine import QUIT_FILE, STOP_FILE, Engine, Quit, live_blockers, run_forever
from .news import News
from .store import Store


def doctor(cfg, store) -> int:
    b, bad = Broker(cfg), 0
    a = b.account()
    print(f"Счёт {a.login} | {a.server} | {'ДЕМО' if b.is_demo() else 'РЕАЛЬНЫЙ'} | {a.equity:.2f} {a.currency} | "
          f"режим: {cfg.mode}")
    print("Торговля:", b.ready() or "готово")
    print("Новости:", "календарь получен" if News(cfg.news).upcoming(["USD"]) is not None else
          "календарь НЕ ПОЛУЧЕН (сделки не откроются)")
    for x in live_blockers(cfg, store, int(a.login)):
        print("Реальный счёт закрыт:", x)
    cap = symbols.capital(cfg, a.equity)
    print(f"\nКапитал для расчёта {cap:.2f}, риск на сделку {cap * cfg.risk.risk_per_trade_pct / 100:.2f}")
    print(f"{'инструмент':<12}{'мин. лот':>9}{'убыток по стопу':>17}{'нужен капитал':>15}{'спред/стоп':>12}")
    for s in cfg.symbols:
        r = symbols.inspect(b, cfg, s.name, a.equity)
        if r["error"]:
            bad += 1
            print(f"{s.name:<12} ОШИБКА: {r['error']}")
        else:
            print(f"{s.name:<12}{r['min_lot']:>9}{r['loss']:>17.2f}{r['need']:>15}{r['spread_pct']:>11.0f}%"
                  f"  {symbols.PROBLEM[r['problem']]}")
    return bool(bad)


def main() -> int:
    ap = argparse.ArgumentParser(prog="trader")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="проверить связь, инструменты и капитал (без ордеров)")
    bt = sub.add_parser("backtest", help="проверить стратегии на истории")
    bt.add_argument("--bars", type=int, default=20000)
    sub.add_parser("once", help="одна проверка рынка")
    sub.add_parser("run", help="постоянная работа")
    sub.add_parser("status", help="состояние и последние сделки")
    sub.add_parser("review", help="разбор последних сделок с Claude")
    st = sub.add_parser("stop", help="не открывать новые сделки")
    st.add_argument("--close", action="store_true", help="закрыть и открытые позиции бота")
    sub.add_parser("resume", help="снова разрешить сделки")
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
            raise BrokerError("режим ДЕМО, но в терминале открыт РЕАЛЬНЫЙ счёт. Войдите в демо-счёт")
        if cfg.mode == "live":
            if b.is_demo():
                raise BrokerError("режим реального счёта, но в терминале открыт ДЕМО")
            if x := live_blockers(cfg, store, login):
                raise BrokerError("реальный счёт закрыт: " + "; ".join(x))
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
            print(f"{s.name}: {len(df)} баров, с {df.time.iloc[0]:%Y-%m-%d}, спред {sp:.5g}")
            parts.append(backtest.run(df, s.name, cfg, sp))
        print("\n" + backtest.report(pd.concat(parts)))
    elif args.cmd in ("once", "run"):
        held = lock.acquire(HOME / "data" / "lock")  # jarayon tugaguncha ushlab turiladi
        if held is None:
            print("Бот уже работает.")
            return 1
        QUIT_FILE.unlink(missing_ok=True)
        (HOME / "data" / "bot.pid").write_text(str(os.getpid()))
        if args.cmd == "once":
            engine().cycle()
        else:
            engine()  # sozlama xatosi darhol ko'rinsin
            notify.send(f"▶️ AI Trader запущен: {'демо-счёт' if cfg.mode == 'demo' else 'РЕАЛЬНЫЙ СЧЁТ'}")
            try:
                run_forever(cfg, engine)
            except Quit:
                QUIT_FILE.unlink(missing_ok=True)
                notify.send("⏹ AI Trader выключен. Стопы и цели открытых позиций остаются у брокера.")
    elif args.cmd == "status":
        for k in ("day", "halted", "day_start", "peak", "trades_today", "calls_today", "tok_in", "tok_out"):
            print(f"{k:<13}{store.get(k)}")
        print("Пауза:", STOP_FILE.exists(), "| демо (дней, закрытых сделок):", store.demo_record())
        for t in store.rows("SELECT * FROM trades ORDER BY opened DESC LIMIT 10"):
            print(t["opened"][:16], t["mode"], t["symbol"], t["side"], t["strategy"], t["profit"])
    elif args.cmd == "review":
        tr = store.rows("SELECT * FROM trades WHERE closed IS NOT NULL ORDER BY closed DESC LIMIT 30")
        text = Brain(cfg.claude, store).weekly_review({"trades": tr}) if tr else "Закрытых сделок нет."
        print(text)
    elif args.cmd == "stop":
        control.stop()
        print("Новые сделки не открываются. Стопы открытых позиций остаются.")
        if args.close:
            Engine(cfg, Broker(cfg), store, None, None).flatten("остановка вручную")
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
        print(f"ОШИБКА: {e}")
        sys.exit(1)


if __name__ == "__main__":
    run_cli()
