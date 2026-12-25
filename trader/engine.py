"""Asosiy sikl: qo'riqchi har daqiqa, tahlil jadval bo'yicha."""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone

from . import notify, risk
from .broker import Broker, BrokerError, forex_open
from .config import HOME, Config
from .strategies import MIN_BARS, features, signals

log = logging.getLogger("engine")
STOP_FILE = HOME / "STOP"
QUIT_FILE = HOME / "data" / "quit"


SIDE = {"buy": "покупка", "sell": "продажа"}
STRATEGY = {"trend_pullback": "Откат по тренду", "range_reversal": "Отскок от границы", "breakout": "Пробой"}
HALT = {"daily": "дневной лимит убытка", "drawdown": "максимальная просадка"}


def live_blockers(cfg: Config, store, login: int) -> list[str]:
    if cfg.mode != "live":
        return []
    out = []
    if os.getenv("LIVE_CONFIRM_ACCOUNT", "").strip() != str(login):
        out.append("LIVE_CONFIRM_ACCOUNT не совпадает с номером счёта")
    days, n = store.demo_record()
    if days < cfg.live_gate.min_demo_days:
        out.append(f"дней на демо: {days:.0f} из {cfg.live_gate.min_demo_days}")
    if n < cfg.live_gate.min_demo_trades:
        out.append(f"закрытых демо-сделок: {n} из {cfg.live_gate.min_demo_trades}")
    return out


class Engine:
    def __init__(self, cfg: Config, broker: Broker, store, brain, news, say=notify.send):
        self.cfg, self.b, self.st, self.brain, self.news, self.say = cfg, broker, store, brain, news, say

    # --- qo'riqchi ---
    def snapshot(self) -> risk.Account:
        a = self.b.account()
        self.st.roll(int(a.login), float(a.equity))
        return risk.Account(float(a.equity), self.st.get("day_start"), self.st.get("peak"),
                            self.st.get("trades_today", 0), self.st.get("halted", ""), self.b.positions())

    def flatten(self, why: str) -> None:
        for p in self.b.positions():
            try:
                self.b.close(p)
                self.say(f"⛔ {p.symbol}: позиция закрыта ({HALT.get(why, why)})")
            except BrokerError as e:
                self.say(f"❗ {p.symbol}: не удалось закрыть: {e}. Закройте вручную в терминале!")

    def guard(self) -> risk.Account:
        """Limitlarni tekshiradi, kerak bo'lsa hammasini yopadi. Claude qatnashmaydi."""
        a = self.snapshot()
        why = risk.breached(self.cfg.risk, a)
        if why and (a.halted != why or a.positions):
            if a.halted != "drawdown":
                self.st.set("halted", why)
            if a.halted != why:
                self.st.log("halt", why=why, equity=a.equity)
                self.say(f"⛔ Достигнут лимит: {HALT.get(why, why)}. Средства {a.equity:.2f}. Торговля остановлена.")
            self.flatten(why)
            a = self.snapshot()
        for p in a.positions:
            if not p.sl:
                self.say(f"❗ {p.symbol}: нет стоп-лосса, закрываю позицию")
                self.b.close(p)
        self.sync_closed()
        return a

    def sync_closed(self) -> None:
        pos = self.b.positions()
        live, known = {p.ticket for p in pos}, {r["ticket"] for r in self.st.rows("SELECT ticket FROM trades")}
        for p in pos:
            if p.ticket not in known:  # order javobi yo'qolgan, lekin pozitsiya ochilgan
                self.st.trade_opened(ticket=p.ticket, account=self.st.get("account"), mode=self.cfg.mode,
                                     symbol=p.symbol, strategy="восстановлена", side=p.side, volume=p.volume,
                                     entry=p.entry, sl=p.sl, tp=p.tp, risk=p.risk_money if p.sl else 0,
                                     reason="ответ на ордер потерян")
                self.say(f"ℹ️ {p.symbol}: найдена позиция, ответ по которой был потерян. Добавил в журнал")
        for t in self.st.rows("SELECT * FROM trades WHERE closed IS NULL AND account=?", self.st.get("account")):
            if t["ticket"] in live:
                continue
            profit = self.b.closed_profit(t["ticket"])
            if profit is not None:
                self.st.trade_closed(t["ticket"], profit)
                self.say(f"{'✅' if profit >= 0 else '🔻'} {t['symbol']} ({SIDE.get(t['side'], t['side'])}) закрыта: {profit:+.2f}")

    # --- tahlil ---
    def cycle(self) -> None:
        a = self.guard()
        if a.positions:
            self.manage(a)
        why = ("новые сделки на паузе" if STOP_FILE.exists() else HALT.get(a.halted, a.halted) or self.b.ready())
        if why:
            self.st.log("skip", why=why)
            log.info("новых сделок не будет: %s", why)
            return
        self.entries()

    def _market(self, name: str, f) -> dict:
        r = f.iloc[-1]
        keys = ("close", "ema20", "atr", "atr_slow", "adx", "rsi", "rng_hi", "rng_lo", "e50", "e200")
        last = f.tail(12)[["time", "open", "high", "low", "close"]]
        return {"symbol": name, "h4_trend": int(r.trend), **{k: float(f"{r[k]:.6g}") for k in keys},
                "last_h1_bars": [[str(x.time), x.open, x.high, x.low, x.close] for x in last.itertuples()]}

    def entries(self) -> None:
        a, found, ctx, seen, closed, failed = self.snapshot(), {}, [], 0, 0, []
        newest = self.b.server_now()
        for s in self.cfg.symbols:
            try:
                if s.kind == "forex" and not forex_open():
                    closed += 1
                    continue
                if newest - int(self.b.tick(s.name).time) > 900:
                    closed += 1
                    continue  # bu instrument bozori yopiq
                f = features(self.b.bars(s.name), self.cfg.strategy_params)
                if len(f) < MIN_BARS:
                    log.warning("%s: мало истории (%d баров)", s.name, len(f))
                    continue
                ok = []
                seen += 1
                for c in signals(f, len(f) - 1, s.name, self.cfg.strategies, self.cfg.strategy_params):
                    why = self.news.blocked(s.currencies) if s.currencies else ""
                    t = self.b.ticket(c)
                    if not why and abs(t.entry - c.close) > 0.3 * abs(c.close - c.stop):
                        why = "цена ушла от сигнала"
                    v = risk.check(self.cfg.risk, a, t)
                    why = why or ("" if v.ok else v.reason)
                    self.st.log("candidate", s.name, id=c.id, rejected=why)
                    if not why:
                        ok.append((c, t, v))
                for c, t, v in ok:
                    found[c.id] = c
                    ctx.append({"candidate_id": c.id, "strategy": c.strategy, "side": c.side, "entry": t.entry,
                                "stop": t.stop, "target": t.target, "rr": round(t.rr, 2),
                                "spread_pct_of_stop": round(100 * t.spread / abs(t.entry - t.stop), 1),
                                "events_next_24h": self.news.upcoming(s.currencies) or [],
                                "market": self._market(s.name, f)})
            except BrokerError as e:
                failed.append(s.name)
                log.warning("%s пропущен: %s", s.name, e)
        self.st.log("scan", checked=seen, closed=closed, failed=failed, found=len(found))
        if not found:
            log.info("подходящих ситуаций нет")
            return  # Claude chaqirilmaydi: xarajat yo'q

        data = {"utc_now": datetime.now(timezone.utc).isoformat(timespec="minutes"), "candidates": ctx,
                "open_positions": [{"symbol": p.symbol, "side": p.side} for p in a.positions]}
        for r in self.brain.review_entries(data, list(found)):
            c = found[r.candidate_id]
            self.st.log("review", c.symbol, **r.model_dump())
            if r.verdict == "approve":
                self.execute(c, r.reason)

    def execute(self, c, reason: str) -> None:
        # Claude o'ylagan paytda narx, limit va STOP o'zgargan bo'lishi mumkin: hammasi qaytadan
        try:
            if STOP_FILE.exists():
                return
            a, t = self.snapshot(), self.b.ticket(c)
            why = self.news.blocked(self.b.sym[c.symbol].currencies)
            if not why and abs(t.entry - c.close) > 0.3 * abs(c.close - c.stop):
                why = "цена ушла от сигнала"
            v = risk.check(self.cfg.risk, a, t)
            if why or not v.ok:
                self.st.log("rejected", c.symbol, id=c.id, why=why or v.reason)
                return
            if self.cfg.mode == "live" and (b := live_blockers(self.cfg, self.st, int(self.b.account().login))):
                raise BrokerError("; ".join(b))
            # Orderdan OLDIN sanaladi: javob yo'qolsa ham limit oshib ketmaydi
            self.st.set("trades_today", a.trades_today + 1)
            p = self.b.open(t, v.volume, f"ai {c.strategy}")
            self.st.trade_opened(ticket=p.ticket, account=self.st.get("account"), mode=self.cfg.mode,
                                 symbol=c.symbol, strategy=c.strategy, side=c.side, volume=p.volume, entry=p.entry,
                                 sl=p.sl, tp=p.tp, risk=v.risk_money, reason=reason)
            self.say(f"🟢 [{'ДЕМО' if self.cfg.mode == 'demo' else 'РЕАЛЬНЫЙ СЧЁТ'}] {c.symbol}: {SIDE[c.side]} "
                     f"{p.volume} лот по {p.entry}\nСтоп {p.sl}, цель {p.tp}, риск {v.risk_money:.2f}\n"
                     f"{STRATEGY.get(c.strategy, c.strategy)}: {reason}")
        except BrokerError as e:
            self.st.log("order_error", c.symbol, id=c.id, error=str(e))
            self.say(f"❗ {c.symbol}: {e}")

    def manage(self, a: risk.Account) -> None:
        for p in a.positions:
            try:
                if self.b.server_now() - p.opened > self.cfg.risk.max_hold_days * 86400:
                    self.b.close(p)
                    self.say(f"⏱ {p.symbol}: истёк срок удержания, позиция закрыта")
                    continue
                row = self.st.rows("SELECT * FROM trades WHERE ticket=?", p.ticket)
                if not row or p.symbol not in self.b.sym:
                    continue
                r_now = p.profit / row[0]["risk"] if row[0]["risk"] else 0
                f = features(self.b.bars(p.symbol), self.cfg.strategy_params)
                d = self.brain.manage({
                    "position": {k: row[0][k] for k in ("symbol", "strategy", "side", "entry", "tp", "reason", "opened")},
                    "current_stop": p.sl, "r_multiple_now": round(r_now, 2), "market": self._market(p.symbol, f),
                    "events_next_24h": self.news.upcoming(self.b.sym[p.symbol].currencies),
                    "allowed_actions": "hold; breakeven (only at or above 1R); close"})
                if d is None:
                    continue  # Claude javob bermasa broker stop/maqsadi ishlayveradi
                self.st.log("manage", p.symbol, r=r_now, **d.model_dump())
                if d.action == "close":
                    self.b.close(p)
                    self.say(f"{p.symbol}: закрыта по решению Claude ({r_now:+.1f}R). {d.reason}")
                elif d.action == "breakeven" and r_now >= 1 and self.b.breakeven(p):
                    self.say(f"{p.symbol}: стоп перенесён в безубыток ({r_now:+.1f}R)")
            except BrokerError as e:
                log.warning("%s: ошибка сопровождения: %s", p.symbol, e)
        self.sync_closed()

    def due(self, now: datetime) -> str:
        """Hozir bajarilishi kerak bo'lgan jadval nuqtasi. 10 daqiqadan kechiksa o'tkaziladi."""
        for t in self.cfg.schedule_utc:
            h, m = map(int, t.split(":"))
            late = (now.hour * 60 + now.minute) - (h * 60 + m)
            key = f"{now.date()} {t}"
            if 0 <= late < 10 and self.st.get("last_slot") != key:
                return key
        return ""


class Quit(Exception):
    """Foydalanuvchi so'radi: sikllar orasida toza chiqish."""


def pause(seconds: float, step=time.sleep) -> None:
    for _ in range(max(1, int(seconds))):
        if QUIT_FILE.exists():
            raise Quit
        step(1)


def run_forever(cfg: Config, make_engine, sleep=pause) -> None:
    eng, down, wait = None, False, 15
    while True:
        try:
            if eng is None:
                eng = make_engine()
                if down:
                    notify.send("🔌 Связь с MT5 восстановлена")
                down, wait = False, 15
            if key := eng.due(datetime.now(timezone.utc)):
                eng.st.set("last_slot", key)  # avval belgilanadi: xato bo'lsa takrorlanmaydi
                eng.cycle()
            else:
                eng.guard()
            sleep(60)
        except (KeyboardInterrupt, Quit):
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("ошибка цикла")
            if not down:
                notify.send(f"🔌 Нет связи с MT5: {e}. Новых ордеров не будет, стопы остаются у брокера.")
            eng, down = None, True
            sleep(wait)
            wait = min(wait * 2, 300)
