"""MT5 ulanishi. Parol so'ramaydi: terminalga foydalanuvchi o'zi kirgan bo'ladi."""
from __future__ import annotations

import logging
import socket
from datetime import datetime, timedelta, timezone

import pandas as pd

from .config import Config, SymbolCfg
from .risk import OpenPos, Ticket
from .strategies import Candidate, resolve

log = logging.getLogger("broker")


class BrokerError(RuntimeError):
    pass


def bridge_reachable(cfg: Config) -> bool:
    try:
        socket.create_connection((cfg.broker.host, cfg.broker.port), timeout=2).close()
        return True
    except OSError:
        return False


def terminal_arg(cfg: Config) -> str:
    """MT5 yo'li. Wine'da Linux yo'li Windows ko'rinishiga o'tkaziladi."""
    p = cfg.broker.terminal
    if cfg.broker.backend == "mt5linux" and "/drive_c/" in p:
        return "C:\\" + p.split("/drive_c/", 1)[1].replace("/", "\\")
    return p


def connect(cfg: Config):
    if cfg.broker.backend == "native":
        import MetaTrader5 as mt5  # type: ignore
    else:
        if not bridge_reachable(cfg):  # mt5linux o'zi 60 soniya urinib ko'radi
            raise BrokerError(f"Мост MT5 ({cfg.broker.host}:{cfg.broker.port}) не запущен")
        from mt5linux import MetaTrader5
        mt5 = MetaTrader5(host=cfg.broker.host, port=cfg.broker.port, timeout=60,
                          autostart=False, search_on_init=False)
    path = terminal_arg(cfg)
    if not (mt5.initialize(path) if path else mt5.initialize()):
        raise BrokerError(f"MT5 не отвечает: {mt5.last_error()}")
    return mt5


class Broker:
    def __init__(self, cfg: Config, mt5=None):
        self.cfg = cfg
        self.sym = {s.name: s for s in cfg.symbols}
        self.mt5 = mt5 if mt5 is not None else connect(cfg)

    def _need(self, value, what: str):
        if value is None:
            raise BrokerError(f"{what}: {self.mt5.last_error()}")
        return value

    # --- hisob ---
    def account(self):
        return self._need(self.mt5.account_info(), "account_info")

    def is_demo(self) -> bool:
        return int(self.account().trade_mode) == 0  # ACCOUNT_TRADE_MODE_DEMO

    def ready(self) -> str:
        """Bo'sh satr = savdoga tayyor, aks holda sababi."""
        t = self._need(self.mt5.terminal_info(), "terminal_info")
        a = self.account()
        if not t.connected:
            return "терминал не подключён к серверу брокера"
        if not t.trade_allowed:
            return "в терминале выключена кнопка «Алготрейдинг» (Algo Trading)"
        if not (a.trade_allowed and a.trade_expert):
            return "на этом счёте запрещена автоматическая торговля"
        return ""

    # --- bozor ---
    def info(self, symbol: str):
        i = self._need(self.mt5.symbol_info(symbol), f"symbol_info({symbol})")
        if not i.visible:
            self.mt5.symbol_select(symbol, True)
            i = self._need(self.mt5.symbol_info(symbol), f"symbol_info({symbol})")
        return i

    def tick(self, symbol: str):
        t = self._need(self.mt5.symbol_info_tick(symbol), f"tick({symbol})")
        if t.bid <= 0 or t.ask < t.bid:
            raise BrokerError(f"{symbol}: нет корректной цены")
        return t

    def bars(self, symbol: str, count: int = 2000) -> pd.DataFrame:
        # start_pos=1: hali yopilmagan sham olinmaydi
        r = self._need(self.mt5.copy_rates_from_pos(symbol, self.mt5.TIMEFRAME_H1, 1, count),
                       f"bars({symbol})")
        df = pd.DataFrame(r)
        if df.empty:
            raise BrokerError(f"{symbol}: нет истории")
        df["time"] = pd.to_datetime(df["time"], unit="s")
        return df

    def _type(self, side: str) -> int:
        return self.mt5.ORDER_TYPE_BUY if side == "buy" else self.mt5.ORDER_TYPE_SELL

    def loss(self, symbol: str, side: str, volume: float, start: float, stop: float) -> float:
        """Narx start'dan stop'ga borsa yo'qoladigan pul (musbat = zarar)."""
        p = self.mt5.order_calc_profit(self._type(side), symbol, float(volume), float(start), float(stop))
        return -float(self._need(p, f"order_calc_profit({symbol})"))

    def ticket(self, c: Candidate) -> Ticket:
        i, t = self.info(c.symbol), self.tick(c.symbol)
        s: SymbolCfg = self.sym[c.symbol]
        entry = float(t.ask if c.side == "buy" else t.bid)
        _, target, rr = resolve(c, entry, self.cfg.risk.min_rr)
        margin = self._need(self.mt5.order_calc_margin(self._type(c.side), c.symbol, 1.0, entry),
                            f"margin({c.symbol})")
        return Ticket(
            symbol=c.symbol, side=c.side, entry=entry, stop=round(float(c.stop), i.digits),
            target=round(float(target), i.digits), rr=rr, spread=float(t.ask - t.bid),
            loss_per_lot=self.loss(c.symbol, c.side, 1.0, entry, c.stop), margin_per_lot=float(margin),
            vol_min=float(i.volume_min), vol_step=float(i.volume_step), vol_max=float(i.volume_max),
            currencies=tuple(s.currencies), kind=s.kind)

    # --- pozitsiyalar ---
    def positions(self) -> list[OpenPos]:
        out = []
        for p in self._need(self.mt5.positions_get(), "positions_get"):
            if p.magic != self.cfg.broker.magic:
                continue
            side = "buy" if p.type == 0 else "sell"
            # Stopsiz pozitsiya: xavf cheksiz deb olinadi, yangi bitim ochilmaydi
            risk = self.loss(p.symbol, side, p.volume, p.price_current, p.sl) if p.sl else float("inf")
            s = self.sym.get(p.symbol)
            out.append(OpenPos(int(p.ticket), p.symbol, side, float(p.volume), float(p.price_open),
                               float(p.sl), float(p.tp), float(p.profit + p.swap), risk,
                               tuple(s.currencies) if s else (), int(p.time)))
        return out

    # --- orderlar ---
    def _filling(self, symbol: str) -> int:
        m = int(self.info(symbol).filling_mode)
        if m & 1:
            return self.mt5.ORDER_FILLING_FOK
        return self.mt5.ORDER_FILLING_IOC if m & 2 else self.mt5.ORDER_FILLING_RETURN

    def _guard_mode(self) -> None:
        # Har orderdan oldin: hisob almashtirilgan bo'lishi mumkin
        if self.cfg.mode == "demo" and not self.is_demo():
            raise BrokerError("режим ДЕМО, но открыт РЕАЛЬНЫЙ счёт: ордер не отправлен")

    def _send(self, req: dict, check: bool = True):
        self._guard_mode()
        if check:
            r = self._need(self.mt5.order_check(req), "order_check")
            if r.retcode != 0:
                raise BrokerError(f"проверка ордера не пройдена: {r.retcode} {r.comment}")
        # Javob kelmasa qayta yuborilmaydi: order o'tgan bo'lishi mumkin
        r = self._need(self.mt5.order_send(req), "order_send (результат неизвестен)")
        if r.retcode not in (self.mt5.TRADE_RETCODE_DONE, self.mt5.TRADE_RETCODE_DONE_PARTIAL):
            raise BrokerError(f"ордер отклонён: {r.retcode} {r.comment}")
        return r

    def open(self, t: Ticket, volume: float, comment: str) -> OpenPos:
        i = self.info(t.symbol)
        if abs(t.entry - t.stop) <= i.trade_stops_level * i.point:
            raise BrokerError("стоп ближе минимального расстояния брокера")
        self._send({
            "action": self.mt5.TRADE_ACTION_DEAL, "symbol": t.symbol, "volume": float(volume),
            "type": self._type(t.side), "price": float(t.entry), "sl": float(t.stop),
            "tp": float(t.target), "deviation": self.cfg.broker.deviation_points,
            "magic": self.cfg.broker.magic, "comment": comment[:25],
            "type_time": self.mt5.ORDER_TIME_GTC, "type_filling": self._filling(t.symbol)})
        pos = next((p for p in self.positions() if p.symbol == t.symbol), None)
        if pos is None:
            raise BrokerError("ордер прошёл, но позиция не найдена: проверьте терминал")
        if not pos.sl:
            self.close(pos)
            raise BrokerError("стоп не установлен, позиция сразу закрыта")
        return pos

    def close(self, p: OpenPos) -> None:
        t = self.tick(p.symbol)
        self._send({
            "action": self.mt5.TRADE_ACTION_DEAL, "symbol": p.symbol, "volume": float(p.volume),
            "type": self._type("sell" if p.side == "buy" else "buy"), "position": p.ticket,
            "price": float(t.bid if p.side == "buy" else t.ask),
            "deviation": self.cfg.broker.deviation_points * 5, "magic": self.cfg.broker.magic,
            "comment": "ai-trader close", "type_time": self.mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(p.symbol)}, check=False)

    def breakeven(self, p: OpenPos) -> bool:
        """Stopni kirish narxiga suradi. Stopni kengaytirish imkoni yo'q."""
        i, t = self.info(p.symbol), self.tick(p.symbol)
        gap = i.trade_stops_level * i.point
        sl = round(p.entry, i.digits)
        if p.side == "buy" and not (sl > p.sl and t.bid - gap > sl):
            return False
        if p.side == "sell" and not (sl < p.sl and t.ask + gap < sl):
            return False
        self._send({"action": self.mt5.TRADE_ACTION_SLTP, "symbol": p.symbol,
                    "position": p.ticket, "sl": float(sl), "tp": float(p.tp)})
        return True

    def closed_profit(self, ticket: int) -> float | None:
        """Yopilgan pozitsiya natijasi (komissiya va svop bilan) yoki None."""
        deals = self._need(self.mt5.history_deals_get(position=int(ticket)), "history_deals_get")
        if not any(d.entry in (1, 3) for d in deals):
            return None
        return float(sum(d.profit + d.commission + d.swap + d.fee for d in deals))

    def server_now(self) -> int:
        """Eng yangi tik vaqti (server soati)."""
        ts = []
        for s in self.sym:
            try:
                ts.append(int(self.tick(s).time))
            except BrokerError as e:
                log.warning("%s", e)
        if not ts:
            raise BrokerError("нет цен ни по одному инструменту")
        return max(ts)


def forex_open(now: datetime | None = None) -> bool:
    n = (now or datetime.now(timezone.utc)) + timedelta(hours=2)  # yakshanba 22:00 UTC -> dushanba
    return n.weekday() < 5
