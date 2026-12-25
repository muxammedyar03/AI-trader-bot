"use strict";
const TOKEN = "__TOKEN__";
const $ = s => document.querySelector(s);
const h = (tag, attrs, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) e[k] = v; else if (k === "class") e.className = v;
    else if (["disabled", "checked", "value"].includes(k)) e[k] = v; else if (v != null) e.setAttribute(k, v);
  }
  e.append(...kids.flat(3).filter(k => k != null && k !== false && k !== "").map(k => k instanceof Node ? k : String(k)));
  return e;
};
const svg = (tag, a, ...kids) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in a) e.setAttribute(k, a[k]); e.append(...kids); return e; };
const put = (e, ...kids) => e.replaceChildren(...kids.flat(3).filter(k => k != null && k !== false && k !== "").map(k => k instanceof Node ? k : String(k)));

async function api(path, body) {
  let r;
  try {
    r = await fetch(path, {method: body === undefined ? "GET" : "POST", headers: {"X-Token": TOKEN, "Content-Type": "application/json"},
      body: body === undefined ? undefined : JSON.stringify(body)});
  } catch (e) { throw new Error("Приложение не отвечает. Закройте его и откройте снова."); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "Ошибка " + r.status);
  return j;
}
let toastT;
function toast(text, err) { const t = $("#toast"); t.textContent = text; t.className = err ? "err" : ""; t.style.display = "block"; clearTimeout(toastT); toastT = setTimeout(() => t.style.display = "none", err ? 8000 : 4000); }
/** Tugma: bosilganda bloklanadi, xato ko'rsatiladi */
const btn = (text, fn, cls, attrs) => {
  const b = h("button", {class: cls || "", type: "button", ...attrs}, text);
  b.onclick = async () => {
    b.disabled = true;
    try { const r = await fn(b); if (r && r.message) toast(r.message); } catch (e) { toast(e.message, true); }
    b.disabled = false; refresh();
  };
  return b;
};
const num = (v, d = 2) => v == null ? "—" : Number(v).toLocaleString("ru-RU", {minimumFractionDigits: d, maximumFractionDigits: d});
const money = v => v == null ? "—" : (v > 0 ? "+" : "") + num(v);
const rr = v => v == null ? "—" : (v > 0 ? "+" : "") + num(v) + " R";
const sgn = v => v > 0 ? "pos" : v < 0 ? "neg" : "";
const when = s => new Date(s).toLocaleString("ru-RU", {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"});
const plural = (n, a, b, c) => n + " " + (n % 10 === 1 && n % 100 !== 11 ? a : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? b : c);
const SIDE = {buy: "Покупка", sell: "Продажа"};
const STRAT = {trend_pullback: "Откат по тренду", range_reversal: "Отскок от границы", breakout: "Пробой", tiklangan: "Восстановлена", "восстановлена": "Восстановлена"};
const KIND = {forex: "Валюты", metal: "Металлы", crypto: "Криптовалюты", index: "Индексы", stock: "Акции и ETF", energy: "Энергоносители", other: "Другое"};
const HALT = {daily: "Достигнут дневной лимит убытка. Торговля возобновится завтра сама.", drawdown: "Достигнута максимальная просадка. Бот не торгует, пока вы не разрешите."};
const dl = rows => h("dl", {class: "facts"}, rows.map(([k, v, c]) => h("div", {}, h("dt", {}, k), h("dd", {class: c || ""}, v))));
const table = (cols, rows, empty) => rows.length ? h("div", {class: "scroll"}, h("table", {}, h("thead", {}, h("tr", {}, cols.map(c => h("th", {class: c[2] || ""}, c[0])))),
  h("tbody", {}, rows.map(r => h("tr", {}, cols.map(c => h("td", {class: (c[2] || "") + " " + (c[3] ? c[3](r) : "")}, c[1](r)))))))) : h("p", {class: "mut"}, empty);
const tabs = (names, cur, pick) => h("div", {class: "tabs"}, Object.entries(names).map(([k, v]) => h("button", {type: "button", class: String(k) === String(cur) ? "on" : "", "aria-pressed": String(k) === String(cur), onclick: () => pick(k)}, v)));

let S = null, CFG = null, page = "home", view = null;
const loadCfg = async () => CFG = await api("/api/settings");
const saveCfg = async body => { const r = await api("/api/settings", body); CFG = r.settings; return r; };

/* ---------- Главная ---------- */
function describe(a) {
  const st = STRAT[(a.id || "").split(":")[1]] || "", side = {buy: "покупка", sell: "продажа"}[(a.id || a.candidate_id || "").split(":")[2]] || "";
  if (a.kind === "scan") {
    if (!a.checked) return a.failed && a.failed.length ? "Нет данных по инструментам: " + a.failed.join(", ") : "Рынки закрыты, проверять нечего.";
    return `Проверено: ${plural(a.checked, "инструмент", "инструмента", "инструментов")}. ` + (a.found ? `Подошло ситуаций: ${a.found}, отправлены на проверку Claude.` : "Подходящих ситуаций нет, это обычный результат.")
      + (a.failed && a.failed.length ? " Нет данных: " + a.failed.join(", ") + "." : "");
  }
  if (a.kind === "skip") return "Новых сделок не будет: " + a.why + ".";
  if (a.kind === "candidate") return a.rejected ? `${a.symbol}: ${st.toLowerCase()} (${side}) отклонён правилами риска: ${a.rejected}.` : null;
  if (a.kind === "review") return `${a.symbol}: Claude ${a.verdict === "approve" ? "одобрил сделку" : "отказался от сделки"}. ${a.reason}`;
  if (a.kind === "rejected") return `${a.symbol}: сделка отменена перед отправкой: ${a.why}.`;
  if (a.kind === "order_error") return `${a.symbol}: ордер не исполнен: ${a.error}`;
  if (a.kind === "halt") return HALT[a.why] || "Торговля остановлена.";
  if (a.kind === "manage") return `${a.symbol}: Claude решил ${{hold: "держать позицию", close: "закрыть позицию", breakeven: "перенести стоп в безубыток"}[a.action]}. ${a.reason}`;
  return null;
}
function left(iso) { const m = Math.max(0, Math.ceil((new Date(iso) - new Date()) / 60000)); return m < 60 ? m + " мин" : Math.floor(m / 60) + " ч " + m % 60 + " мин"; }

const pageHome = root => {
  const hero = h("div", {class: "hero"}), setup = h("div"), rest = h("div"); put(root, hero, setup, rest);
  let setupKey = "", st = null;
  const loadStats = async () => { st = await api("/api/stats"); };
  const keys = {}, same = (k, v) => { v = JSON.stringify(v); if (keys[k] === v) return true; keys[k] = v; return false; };  // o'zgarmagan qism qayta chizilmaydi
  function drawHero() {
    const b = S.bot, m = S.mt5, l = S.launch; if (same("hero", [b.running, b.halted, b.stop_file, {...m, checking: 0}, l, S.config.mode, left(S.next_check || S.now)])) return;
    const fail = l.steps.find(s => s.status === "fail");
    const halted = b.halted, paused = b.stop_file;
    let title, text, actions = [];
    if (l.busy) { title = "Запускаю"; text = "Обычно это занимает меньше минуты."; }
    else if (b.running) {
      title = halted ? "Торговля остановлена лимитом" : paused ? "Бот на паузе" : m.state === "ok" || m.state === "unknown" ? "Бот работает" : "Бот ждёт связи с MetaTrader 5";
      text = halted ? HALT[halted] : paused ? "Новые сделки не открываются, открытые остаются под контролем." : m.state === "ok" || m.state === "unknown" ? `Следующая проверка рынка через ${left(S.next_check)}.` : m.message;
      if (halted === "drawdown") actions.push(btn("Разрешить торговлю", () => confirm("Просадка будет считаться заново от текущих средств. Продолжить?") && api("/api/bot/resume", {}), "pri"));
      else if (paused) actions.push(btn("Продолжить", () => api("/api/bot/resume", {}), "pri big"));
      else if (!halted) actions.push(btn("Пауза", () => api("/api/bot/stop", {})));
      actions.push(btn("Выключить бота", () => confirm("Пока бот выключен, дневной лимит убытка не контролируется. Стопы и цели останутся у брокера. Выключить?") && api("/api/bot/quit", {})));
    } else {
      title = "Бот выключен"; text = "Одна кнопка откроет MetaTrader 5, проверит связь и запустит бота на демо-счёте.";
      if (S.config.mode === "live") text = "В настройках включён реальный счёт: бот будет торговать настоящими деньгами.";
      actions.push(btn(fail ? "Повторить" : "Запустить", async () => { await api("/api/launch", {}); }, "pri big"));
    }
    if (l.busy || (fail && !b.running)) {
      if (fail) { title = "Не хватает одного шага"; text = fail.message; actions = [...failAction(fail), ...actions]; }
      put(hero, h("h1", {}, title), h("p", {class: fail ? "" : "mut"}, text), h("ol", {class: "chain"}, l.steps.map(s => h("li", {class: s.status}, s.title))), h("div", {class: "btns"}, actions));
    } else {
      const ok = m.state === "ok";
      put(hero, h("h1", {}, title), h("p", {class: "mut"}, text), h("div", {class: "btns"}, actions),
        h("p", {class: "small mut", style: "margin:16px 0 0"}, m.login ? `${m.demo ? "Демо-счёт" : "Реальный счёт"} ${m.login}, ${m.server}. Средства: ${num(m.equity)} ${m.currency}.` + (ok ? "" : ` Внимание: ${m.message}.`) : m.message));
    }
  }
  function failAction(f) {
    if (f.action === "bridge") return [btn("Скачать файл моста", b => { b.textContent = "Скачиваю…"; return api("/api/bridge/download", {}).then(r => api("/api/launch", {}).then(() => r)); }, "pri")];
    if (f.action === "key") return [btn("Добавить ключ", () => { const i = $("#key-input"); i ? i.focus() : go("settings"); }, "pri")];
    if (f.action === "pick") return [btn("Выбрать MetaTrader 5", () => go("settings"), "pri")];
    if (f.action === "algo") return [h("span", {class: "small mut"}, "Кнопка «Алготрейдинг» находится на верхней панели MetaTrader 5 и должна стать зелёной.")];
    return [];
  }
  function drawSetup() {
    const k = S.keys, key = !!k.ANTHROPIC_API_KEY, tg = !!(k.TELEGRAM_BOT_TOKEN && k.TELEGRAM_CHAT_ID), traded = !!S.bot.day;
    const id = [key, tg, traded, localHide()].join(); if (id === setupKey) return; setupKey = id;
    if (key && (tg || localHide()) && traded || key && tg && traded) return put(setup);
    put(setup, h("section", {class: "panel"}, h("h2", {}, "Первая настройка"), h("ol", {class: "steps"},
      h("li", {class: key ? "done" : ""}, h("div", {}, h("h3", {}, "Ключ Claude"), key ? h("p", {class: "mut"}, "Ключ добавлен.") : keyForm())),
      h("li", {class: tg ? "done" : ""}, h("div", {}, h("h3", {}, "Уведомления в Telegram"), tg ? h("p", {class: "mut"}, "Telegram подключён.") : [tgForm(), h("p", {class: "small mut", style: "margin-top:8px"}, "Можно пропустить и подключить позже.")])),
      h("li", {}, h("div", {}, h("h3", {}, "Инструменты"), h("p", {class: "mut"}, `Сейчас выбрано: ${S.config.symbols.join(", ")}. Названия у брокеров отличаются, поэтому лучше подобрать их автоматически, когда MetaTrader 5 открыт.`), btn("Подобрать инструменты", () => go("symbols"))))
    )));
  }
  const localHide = () => S.bot.running;
  function drawRest() {
    if (!st) return put(rest); if (same("rest", [st, S.bot, S.mt5.equity, S.activity, S.config])) return;
    const b = S.bot, m = S.mt5, r = S.config.risk, cap = b.day_start ? Math.min(b.day_start, r.capital_cap) : r.capital_cap, lim = cap * r.daily_loss_pct / 100;
    const pnl = m.equity != null && b.day_start && b.day === S.now.slice(0, 10) ? m.equity - b.day_start : null, used = pnl == null ? 0 : Math.max(0, -pnl) / lim * 100;
    const seen = S.activity.map(a => [a, describe(a)]).filter(x => x[1]).slice(0, 14);
    put(rest,
      h("section", {class: "cols"},
        h("div", {class: "panel"}, h("h2", {}, "Сегодня"), h("div", {style: "font-size:26px;font-weight:700", class: sgn(pnl)}, pnl == null ? "—" : money(pnl) + " " + (m.currency || "")),
          h("div", {class: "bar", style: "margin-top:14px"}, h("i", {class: used > 70 ? "hot" : "", style: `width:${Math.min(100, used)}%`})), h("div", {class: "small mut"}, `Использовано ${num(used, 0)}% дневного лимита убытка (${num(lim)}). Сделок: ${b.trades_today} из ${r.max_trades_per_day}.`)),
        h("div", {class: "panel"}, h("h2", {}, "За 30 дней"), dl([["Сделок", st.periods.month.n], ["Результат", money(st.periods.month.net), sgn(st.periods.month.net)], ["Прибыльных", st.periods.month.win_rate == null ? "—" : num(st.periods.month.win_rate, 0) + "%"]]))),
      st.open.length ? h("section", {}, h("h2", {}, "Открытые сделки"), openTable(st.open)) : "",
      h("section", {}, h("h2", {}, "Что делал бот"), seen.length ? h("ul", {class: "feed"}, seen.map(([a, t]) => h("li", {}, h("time", {}, when(a.ts)), h("div", {}, t)))) : h("p", {class: "mut"}, "Здесь появятся результаты проверок: что бот увидел и почему открыл или не открыл сделку.")));
  }
  loadStats().then(() => view === self && drawRest()).catch(() => {});
  let n = 0;
  const self = {update() { drawHero(); drawSetup(); drawRest(); if (++n % 5 === 0) loadStats().catch(() => {}); }};
  return self;
};
const openTable = rows => table([["Инструмент", r => r.symbol], ["Сделка", r => SIDE[r.side]], ["Стратегия", r => STRAT[r.strategy] || r.strategy], ["Объём", r => r.volume, "r"], ["Вход", r => r.entry, "r"], ["Стоп", r => r.sl, "r"], ["Цель", r => r.tp, "r"], ["Риск", r => num(r.risk), "r"], ["Открыта", r => when(r.opened)]], rows, "Открытых сделок нет.");

/* ---------- Формы подключения ---------- */
function keyForm(done) {
  const i = h("input", {type: "password", id: "key-input", autocomplete: "off", placeholder: "sk-ant-…", "aria-label": "Ключ Claude"});
  return h("div", {}, h("p", {class: "mut"}, "Claude проверяет каждую сделку перед открытием. Создайте ключ на сайте Claude и вставьте сюда. Он хранится только на этом компьютере."),
    h("div", {class: "inline"}, i, btn("Проверить и сохранить", async () => {
      const v = i.value.trim(); if (!v) throw new Error("Вставьте ключ.");
      const r = await api("/api/keys", {ANTHROPIC_API_KEY: v}); i.value = ""; toast(r.note || "Ключ работает и сохранён."); done && done();
    }, "pri")), btn("Открыть страницу ключей", () => api("/api/open", {what: "claude_keys"}), "link"));
}
function tgForm() {
  const box = h("div"); let timer;
  const draw = t => {
    clearTimeout(timer);
    if (t.state === "waiting") {
      const n = t.qr.length, cells = []; t.qr.forEach((r, y) => [...r].forEach((c, x) => c === "1" && cells.push(`M${x} ${y}h1v1h-1z`)));
      put(box, h("div", {class: "inline", style: "gap:20px;align-items:flex-start"}, svg("svg", {viewBox: `0 0 ${n} ${n}`, class: "qr", role: "img", "aria-label": "QR-код бота", "shape-rendering": "crispEdges"}, svg("path", {d: cells.join(""), fill: "#000"})),
        h("div", {style: "flex:1 1 260px"}, h("p", {}, "Откройте бота ", h("b", {}, "@" + t.bot), " и нажмите ", h("b", {}, "Start"), ". С телефона проще навести камеру на код."),
          t.candidate ? h("div", {class: "note good"}, h("span", {}, "Боту написал: " + t.candidate + ". Это вы?"), btn("Да, это я", async () => draw(await api("/api/telegram/confirm", {})), "pri")) : h("p", {class: "mut"}, "Жду нажатия Start…"),
          h("div", {class: "btns"}, btn("Открыть в Telegram", () => api("/api/open", {what: "telegram"}), "pri"), btn("Отмена", async () => { await api("/api/telegram/cancel", {}); form(); })))));
      timer = setTimeout(poll, 1500);
    } else if (t.state === "done") { put(box, h("p", {class: "pos"}, "Telegram подключён: " + t.name + ". Вам пришло сообщение.")); }
    else form(t.state === "expired" ? "Время ожидания вышло. Попробуйте ещё раз." : t.error);
  };
  const poll = async () => { if (!box.isConnected) return; try { draw(await api("/api/telegram")); } catch (e) { timer = setTimeout(poll, 3000); } };
  const form = err => {
    const i = h("input", {type: "password", autocomplete: "off", placeholder: "123456789:AA…", "aria-label": "Токен бота"});
    put(box, err ? h("p", {class: "neg"}, err) : "", h("p", {class: "mut"}, "Откройте @BotFather, отправьте команду /newbot, придумайте имя и вставьте сюда токен, который он пришлёт. Chat ID приложение найдёт само."),
      h("div", {class: "inline"}, i, btn("Подключить", async () => { if (!i.value.trim()) throw new Error("Вставьте токен."); draw(await api("/api/telegram/start", {token: i.value})); }, "pri")),
      btn("Открыть @BotFather", () => api("/api/open", {what: "botfather"}), "link"));
  };
  form(); api("/api/telegram").then(t => t.state === "waiting" && draw(t)).catch(() => {});
  return box;
}

/* ---------- Инструменты ---------- */
const CHECKS = {};  // tekshiruv natijalari shu seans uchun
const PROBLEM = {"": ["Подходит", "pos"], capital: ["Не хватает капитала", "neg"], spread: ["Сейчас большой спред", "warn"], history: ["Мало истории", "warn"], error: ["Нет данных", "neg"]};
async function inspect(names, tick) {
  for (let i = 0; i < names.length; i += 4) { const r = await api("/api/instruments/inspect", {names: names.slice(i, i + 4)}); r.items.forEach(x => CHECKS[x.name] = x); CHECKS.$cap = r.capital; tick && tick(); }
}
const pageSymbols = root => {
  const mine = h("div"), auto = h("div"), add = h("div"), res = h("div"); let cat = null, q = 0;
  const has = n => CFG.symbols.some(s => s.name === n);
  const verdict = n => { const c = CHECKS[n]; if (!c) return h("span", {class: "mut"}, "не проверен"); const p = PROBLEM[c.problem]; return h("span", {class: p[1], title: c.error || ""}, p[0]); };
  const toggle = async s => { const list = has(s.name) ? CFG.symbols.filter(x => x.name !== s.name) : [...CFG.symbols, {name: s.name, currencies: s.currencies, kind: s.kind}];
    if (!list.length) throw new Error("Должен остаться хотя бы один инструмент."); const r = await saveCfg({symbols: list}); draw(); if (has(s.name) && !CHECKS[s.name]) inspect([s.name], draw).catch(() => {}); return r; };
  const cols = extra => [["Инструмент", r => r.name], ["Рынок", r => KIND[r.kind]], ["Убыток по стопу", r => CHECKS[r.name] && CHECKS[r.name].loss != null ? num(CHECKS[r.name].loss) : "—", "r"],
    ["Нужен капитал", r => CHECKS[r.name] && CHECKS[r.name].need != null ? num(CHECKS[r.name].need, 0) : "—", "r"], ["Спред от стопа", r => CHECKS[r.name] && CHECKS[r.name].spread_pct != null ? num(CHECKS[r.name].spread_pct, 0) + "%" : "—", "r"], ["Оценка", r => verdict(r.name)], extra];
  function draw() {
    put(mine, h("div", {class: "panel"}, table(cols(["", r => btn("Убрать", () => toggle(r), "", {"aria-label": "Убрать " + r.name})]), CFG.symbols, ""),
      CHECKS.$cap != null ? h("p", {class: "small mut", style: "margin:12px 0 0"}, `Расчёт для капитала ${num(CHECKS.$cap, 0)} и минимального лота. Если капитала не хватает, бот пропускает сигналы по этому инструменту.`) : "",
      h("div", {class: "btns"}, btn("Проверить все", async b => { b.textContent = "Проверяю…"; await inspect(CFG.symbols.map(s => s.name), draw); }))));
    if (cat) {
      const groups = {}; cat.filter(c => c.name).forEach(c => (groups[c.kind] ||= []).push(c));
      put(add, Object.entries(groups).map(([k, l]) => h("div", {style: "margin-bottom:14px"}, h("h3", {style: "margin-bottom:6px"}, KIND[k]), h("div", {class: "chips"}, l.map(c => h("label", {class: "check"}, h("input", {type: "checkbox", checked: has(c.name), onchange: e => toggle(c).then(r => toast(r.message)).catch(x => { e.target.checked = has(c.name); toast(x.message, true); })}), c.title, h("span", {class: "mut small"}, c.name)))))));
    }
  }
  async function pick(b) {
    b.textContent = "Ищу у брокера…"; if (!cat) cat = (await api("/api/instruments/catalog")).items;
    const list = cat.filter(c => c.starter && c.name); if (!list.length) throw new Error("У брокера не нашлось основных валютных пар.");
    await inspect(list.map(c => c.name), () => b.textContent = "Проверяю капитал и спред…");
    const good = list.filter(c => ["", "spread"].includes(CHECKS[c.name].problem)); draw(); b.textContent = "Подобрать автоматически";
    const cheapest = Math.min(...list.map(c => CHECKS[c.name].need).filter(Boolean));
    put(auto, h("div", {class: "note " + (good.length ? "good" : "warn"), style: "margin-top:14px"}, good.length ? [h("span", {}, "Подходят для вашего капитала: " + good.map(c => c.name).join(", ") + "."), btn("Заменить мой список", async () => { const r = await saveCfg({symbols: good.map(c => ({name: c.name, currencies: c.currencies, kind: c.kind}))}); put(auto); draw(); return r; }, "pri")]
      : h("span", {}, `Ни одна основная пара не проходит по капиталу ${num(CHECKS.$cap, 0)}. Для самой доступной нужно около ${num(cheapest, 0)}. Капитал для расчёта меняется в настройках, на демо-счёте это безопасно.`)));
  }
  const search = h("input", {type: "search", placeholder: "Например: Tesla, gold, EURUSD", "aria-label": "Поиск инструмента", oninput: e => { const id = ++q, v = e.target.value; setTimeout(async () => {
    if (id !== q) return; if (v.trim().length < 2) return put(res);
    try { const r = await api("/api/instruments/search?q=" + encodeURIComponent(v)); if (id !== q) return; put(res, h("div", {class: "panel", style: "margin-top:10px"}, table([["Инструмент", x => x.name], ["Описание", x => x.title, "wrap"], ["Рынок", x => KIND[x.kind]], ["", x => btn(has(x.name) ? "Добавлен" : "Добавить", async b => { const o = await toggle(x); b.textContent = has(x.name) ? "Добавлен" : "Добавить"; return o; })]], r.items, "Ничего не найдено у вашего брокера."))); } catch (x) { put(res, h("p", {class: "neg"}, x.message)); } }, 300); }});
  put(root, h("h1", {}, "Инструменты"), h("p", {class: "mut"}, "Чем торгует бот. Названия берутся прямо у вашего брокера, поэтому ошибиться в них нельзя."), h("div", {class: "btns", style: "margin:0 0 16px"}, btn("Подобрать автоматически", pick, "pri")), auto, h("div", {style: "height:14px"}), mine,
    h("section", {}, h("h2", {}, "Добавить"), h("div", {style: "margin:10px 0 18px"}, search, res), add, h("p", {class: "small mut"}, "По акциям бот не отслеживает даты отчётности компаний: цена может резко прыгнуть через стоп.")));
  draw();
  const fresh = CFG.symbols.map(s => s.name).filter(n => !CHECKS[n]);
  api("/api/instruments/catalog").then(r => { cat = r.items; draw(); if (fresh.length) inspect(fresh, draw).catch(() => {}); }).catch(e => put(add, h("p", {class: "mut"}, "Список брокера появится, когда MetaTrader 5 открыт. " + e.message)));
  return {};
};

/* ---------- Стратегии и проверка ---------- */
const INFO = {
  trend_pullback: ["Рынок уверенно идёт в одну сторону и ненадолго откатывается. Бот входит, когда движение возобновилось.", "M4 70 L30 48 L44 56 L74 28 L90 42 L104 34 L146 8", [90, 42]],
  range_reversal: ["Цена долго ходит между двумя уровнями. Бот входит у края и ждёт возврата внутрь.", "M4 40 L22 14 L46 68 L72 14 L98 68 L116 46 L146 26", [98, 68]],
  breakout: ["После спокойного периода цена резко выходит за границу. Бот входит по направлению рывка.", "M4 52 L20 40 L36 54 L54 40 L72 53 L90 41 L104 46 L118 22 L146 8", [118, 22]]};
const PARAM = {
  adx_min: ["Минимальная сила тренда", "Больше: сделок меньше, но тренд заметнее.", 1], touch_bars: ["Как давно был откат, баров", "Сколько часов назад цена могла коснуться средней.", 1],
  stop_buffer_atr: ["Запас за стопом", "В долях обычного часового движения.", .05], bars: ["Период, часов", "За сколько часов ищется граница.", 1], adx_max: ["Максимальная сила тренда", "Меньше: только совсем спокойный рынок.", 1],
  width_atr: ["Минимальная ширина диапазона", "Во сколько раз шире обычного часового движения.", .5], edge_pct: ["Близость к границе, %", "Насколько близко к краю должна подойти цена.", 1], rsi: ["Порог RSI для покупки", "Для продажи берётся зеркальное значение.", 1],
  bar_atr: ["Сила рывка", "Во сколько раз бар больше обычного.", .1], stop_atr: ["Расстояние до стопа", "В обычных часовых движениях.", .1]};
const DAYS = {90: "3 месяца", 180: "6 месяцев", 365: "1 год", 730: "2 года", 1095: "3 года"};
const VERDICT = {few: ["Слишком мало сделок", "Меньше 50 сделок: выводов делать нельзя. Возьмите период длиннее или больше инструментов."],
  positive: ["Преимущество на истории есть", "Прибыль видна и на свежем отрезке. Подтвердите её на демо-счёте: прошлое не гарантирует будущее."],
  unproven: ["Преимущество не доказано", "Такой результат мог получиться случайно. На реальные деньги с ним переходить нельзя."],
  negative: ["Настройки убыточны", "На истории они устойчиво теряют деньги."]};
let draft = null, days = 365, picked = null, shown = null;
const pageStrat = root => {
  const clone = x => JSON.parse(JSON.stringify(x));
  if (!draft) draft = {strategies: clone(CFG.strategies), strategy_params: clone(CFG.strategy_params)};
  if (!picked) picked = new Set(CFG.symbols.map(s => s.name));
  const cards = h("div", {class: "panel"}), bar = h("div"), test = h("div"), result = h("div"), hist = h("div"); let last = "";
  const same = () => JSON.stringify(draft) === JSON.stringify({strategies: CFG.strategies, strategy_params: CFG.strategy_params});
  const drawBar = () => put(bar, same() ? "" : h("div", {class: "note warn", style: "margin:16px 0 0"}, h("span", {}, "Это черновик. Бот пока работает по прежним настройкам."), btn("Применить к боту", async () => { const r = await saveCfg(draft); draw(); return r; }, "pri"), btn("Отменить", () => { draft = null; go("strat"); })));
  function draw() {
    put(cards, Object.keys(INFO).map(k => {
      const on = draft.strategies[k], P = draft.strategy_params[k], [text, path, dot] = INFO[k];
      return h("div", {class: "strat" + (on ? "" : " off")}, svg("svg", {viewBox: "0 0 150 78", "aria-hidden": "true"}, svg("path", {d: path, fill: "none", stroke: "var(--mut)", "stroke-width": 2, "stroke-linejoin": "round"}), svg("circle", {cx: dot[0], cy: dot[1], r: 5.5, fill: "var(--acc)", stroke: "var(--panel)", "stroke-width": 2})),
        h("div", {}, h("label", {class: "check", style: "margin-bottom:4px"}, h("input", {type: "checkbox", checked: on, onchange: e => { draft.strategies[k] = e.target.checked; draw(); }}), h("h2", {style: "margin:0"}, STRAT[k])),
          h("div", {class: "body"}, h("p", {class: "mut"}, text), h("details", {ontoggle: e => open[k] = e.target.open, ...(open[k] ? {open: ""} : {})}, h("summary", {}, "Настройки"), h("div", {class: "params"}, Object.keys(P).map(p => {
            const [lo, hi] = CFG.bounds[k][p], [name, hint, step] = PARAM[p], b = h("b", {}, num(P[p], step < .1 ? 2 : step < 1 ? 1 : 0)), box = h("div", {class: P[p] !== CFG.strategy_params[k][p] ? "chg" : ""});
            box.append(h("label", {}, name, b), h("input", {type: "range", min: lo, max: hi, step, value: P[p], "aria-label": name, oninput: e => { P[p] = Number(e.target.value); b.textContent = num(P[p], step < .1 ? 2 : step < 1 ? 1 : 0); box.className = P[p] !== CFG.strategy_params[k][p] ? "chg" : ""; drawBar(); }}), h("div", {class: "small mut"}, hint)); return box; })),
            h("div", {class: "btns"}, btn("Вернуть стандартные", () => { draft.strategy_params[k] = clone(CFG.defaults[k]); draw(); }))))));
    })); drawBar();
  }
  const open = {};
  function drawTest(b) {
    put(test, h("h2", {}, "Проверка на истории"), h("p", {class: "mut"}, "Покажет, что было бы с этими настройками в прошлом. Ордера не отправляются, Claude не участвует, поэтому проверка бесплатна."),
      tabs(DAYS, days, d => { days = Number(d); drawTest(b); }), h("div", {class: "chips", style: "margin-bottom:14px"}, CFG.symbols.map(s => h("label", {class: "check"}, h("input", {type: "checkbox", checked: picked.has(s.name), onchange: e => e.target.checked ? picked.add(s.name) : picked.delete(s.name)}), s.name))),
      b.running ? h("div", {}, h("div", {class: "bar", style: "max-width:460px"}, h("i", {style: `width:${b.progress}%`})), h("div", {class: "inline"}, h("span", {class: "mut"}, `${b.progress}%, ${b.now}`), btn("Остановить", () => api("/api/backtest/cancel", {}))))
        : btn("Проверить", async () => { drawTest(await api("/api/backtest/start", {...draft, symbols: [...picked], days})); poll(); }, "pri big"), b.error ? h("p", {class: "neg", style: "margin-top:10px"}, b.error) : "");
  }
  async function drawResult(id) {
    if (!id) return put(result); const r = await api("/api/backtest/result?id=" + id), x = r.result, [t, d] = VERDICT[x.verdict]; shown = id;
    const risk = CFG.risk.capital_cap * CFG.risk.risk_per_trade_pct / 100, on = Object.keys(r.strategies).filter(k => r.strategies[k]);
    const rows = [{name: "Все сделки", ...x.all}, {name: "Первые 70% периода", ...x.early}, {name: "Последние 30% периода", ...x.late}, ...x.by_strategy.map(s => ({...s, name: STRAT[s.name]})), ...x.by_symbol];
    put(result, h("section", {class: "panel"}, h("div", {class: "verdict " + x.verdict}, h("h2", {}, t), h("p", {style: "margin:0"}, d)),
      dl([["Сделок", x.all.n], ["Прибыльных", x.all.win_rate == null ? "—" : num(x.all.win_rate, 0) + "%"], ["В среднем на сделку", rr(x.all.avg_r), sgn(x.all.avg_r)], ["Итог", money(x.all.sum_r * risk), sgn(x.all.sum_r)], ["Худшая просадка", "−" + num(x.all.dd_r * risk)]]),
      h("p", {class: "small mut", style: "margin-top:12px"}, `Итог и просадка посчитаны при риске ${num(risk)} на сделку. 1 R равен этому риску.` + (x.low != null ? ` Среднее на сделку с точностью 95%: от ${num(x.low)} до ${num(x.high)} R.` : "") + (x.trials > 1 ? ` Вы проверили уже ${plural(x.trials, "вариант", "варианта", "вариантов")}: чем их больше, тем легче найти случайно красивый, поэтому требования к доказательству растут.` : "")),
      lineChart(x.equity, risk), h("div", {style: "margin-top:18px"}, table([["", s => s.name], ["Сделок", s => s.n, "r"], ["Прибыльных", s => s.win_rate == null ? "—" : num(s.win_rate, 0) + "%", "r"], ["Среднее", s => rr(s.avg_r), "r", s => sgn(s.avg_r)], ["Прибыль/убыток", s => num(s.pf), "r"], ["Просадка", s => num(s.dd_r, 1) + " R", "r"]], rows, "")),
      r.skipped.length ? h("p", {class: "warn small"}, "Пропущено: " + r.skipped.join("; ")) : "", h("p", {class: "small mut", style: "margin-top:12px"}, "Своп, проскальзывание и отбор Claude не учтены. Спред взят текущий."),
      h("div", {class: "btns"}, btn("Взять эти настройки в черновик", () => { draft = {strategies: clone(r.strategies), strategy_params: clone(r.params)}; draw(); toast("Настройки в черновике. Чтобы бот их использовал, нажмите «Применить к боту»."); }))));
  }
  function drawHist(b) {
    put(hist, b.runs.length ? h("section", {}, h("h2", {}, "Прошлые проверки"), table([["Когда", r => when(r.at)], ["Период", r => DAYS[r.days]], ["Стратегии", r => Object.keys(r.strategies).filter(k => r.strategies[k]).map(k => STRAT[k]).join(", "), "wrap"], ["Сделок", r => r.result.all.n, "r"], ["Среднее", r => rr(r.result.all.avg_r), "r", r => sgn(r.result.all.avg_r)], ["Вывод", r => VERDICT[r.result.verdict][0]], ["", r => btn("Открыть", async () => { await drawResult(r.id); result.scrollIntoView({behavior: "smooth"}); })]], b.runs, "")) : "");
  }
  let was = false;
  async function poll() {
    if (!root.contains(test)) return; let b; try { b = await api("/api/backtest"); } catch (e) { return void setTimeout(poll, 2000); }
    drawTest(b); if (was && !b.running) { drawHist(b); if (!b.error && b.runs[0]) drawResult(b.runs[0].id); } was = b.running; if (b.running) setTimeout(poll, 700);
  }
  put(root, h("h1", {}, "Стратегии"), h("p", {class: "mut"}, "Меняйте настройки, проверяйте их на истории и только потом применяйте к боту."), cards, bar, h("section", {}, test), result, hist); draw();
  api("/api/backtest").then(b => { drawTest(b); drawHist(b); was = b.running; if (b.running) poll(); if (shown && b.runs.some(r => r.id === shown)) drawResult(shown); }).catch(e => toast(e.message, true));
  return {};
};
function ticks(lo, hi) { const s = Math.pow(10, Math.floor(Math.log10((hi - lo) / 3))), k = [1, 2, 5, 10].map(x => x * s).find(x => (hi - lo) / x <= 4), out = []; for (let v = Math.ceil(lo / k) * k; v <= hi + 1e-9; v += k) out.push(v); return out; }
function lineChart(pts, risk) {
  if (pts.length < 2) return "";
  const W = 960, H = 230, L = 56, B = 24, T = 10, t0 = +new Date(pts[0][0]), t1 = +new Date(pts.at(-1)[0]) || t0 + 1, vs = pts.map(p => p[1] * risk), lo = Math.min(0, ...vs), hi = Math.max(0, ...vs, lo + 1e-6);
  const X = t => L + (t - t0) / (t1 - t0 || 1) * (W - L - 8), Y = v => T + (hi - v) / (hi - lo) * (H - T - B), xy = pts.map((p, i) => [X(+new Date(p[0])), Y(vs[i])]);
  const dot = svg("circle", {r: 5, fill: "var(--acc)", stroke: "var(--panel)", "stroke-width": 2, visibility: "hidden"}), tip = h("div", {class: "tip"});
  const s = svg("svg", {viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img", "aria-label": "Накопленный результат по сделкам"}, ...ticks(lo, hi).map(v => svg("line", {x1: L, x2: W, y1: Y(v), y2: Y(v), stroke: "var(--line)", "stroke-width": Math.abs(v) < 1e-9 ? 2 : 1})),
    svg("path", {d: "M" + xy.map(p => p.map(n => n.toFixed(1)).join(" ")).join("L"), fill: "none", stroke: "var(--acc)", "stroke-width": 2, "stroke-linejoin": "round", "vector-effect": "non-scaling-stroke"}));
  const box = h("div", {class: "chart", style: "margin-top:16px"}, h("h3", {style: "margin-bottom:6px"}, "Накопленный результат"), h("div", {style: "position:relative"}, s, tip));
  const lab = (l, t, text, right) => h("span", {class: "small mut", style: `position:absolute;left:${l}%;top:${t}px;transform:translate(${right ? "-100%" : "0"},-50%);white-space:nowrap`}, text), wrap = box.lastChild, d = x => new Date(x).toLocaleDateString("ru-RU", {month: "short", year: "numeric"});
  ticks(lo, hi).forEach(v => wrap.append(lab(L / W * 100 - .8, Y(v), num(v + 0, Math.abs(hi - lo) < 5 ? 1 : 0), true))); wrap.append(lab(L / W * 100, H - 6, d(t0)), lab(100, H - 6, d(t1), true));
  s.append(dot);
  wrap.onpointermove = e => { const r = s.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * W; let i = 0; xy.forEach((p, j) => { if (Math.abs(p[0] - x) < Math.abs(xy[i][0] - x)) i = j; }); dot.setAttribute("cx", xy[i][0]); dot.setAttribute("cy", xy[i][1]); dot.setAttribute("visibility", "visible"); tip.textContent = `${new Date(pts[i][0]).toLocaleDateString("ru-RU")}: ${money(vs[i])}`; tip.style.cssText = `display:block;left:${Math.min(92, Math.max(8, xy[i][0] / W * 100))}%;top:${xy[i][1]}px`; };
  wrap.onpointerleave = () => { tip.style.display = "none"; dot.setAttribute("visibility", "hidden"); };
  return box;
}
function barChart(d) {
  if (!d.length) return h("p", {class: "mut"}, "График появится после первой закрытой сделки.");
  const W = 960, H = 210, L = 56, B = 22, vs = d.map(x => x.profit), lo = Math.min(0, ...vs), hi = Math.max(0, ...vs), pad = (hi - lo || 1) * .06, Y = v => 6 + (hi + pad - v) / (hi - lo + 2 * pad || 1) * (H - B - 6), w = Math.min(46, (W - L) / d.length), tip = h("div", {class: "tip"});
  const s = svg("svg", {viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img", "aria-label": "Результат по периодам", style: "height:210px"}, ...ticks(lo, hi || 1).map(v => svg("line", {x1: L, x2: W, y1: Y(v), y2: Y(v), stroke: "var(--line)", "stroke-width": Math.abs(v) < 1e-9 ? 2 : 1})));
  const wrap = h("div", {class: "chart"}, s, tip);
  d.forEach((x, i) => { const y0 = Y(0), y = Y(x.profit), c = L + i * w + w / 2; const g = svg("g", {}, svg("rect", {x: c - w / 2, y: 0, width: w, height: H - B, fill: "transparent"}), svg("rect", {x: c - w / 2 + 2, y: Math.min(y, y0), width: Math.max(2, w - 4), height: Math.max(1.5, Math.abs(y - y0)), rx: 3, fill: x.profit >= 0 ? "var(--good-m)" : "var(--bad-m)"}));
    g.onpointerenter = () => { tip.textContent = `${x.label}: ${money(x.profit)}, ${plural(x.n, "сделка", "сделки", "сделок")}`; tip.style.cssText = `display:block;left:${Math.min(90, Math.max(10, c / W * 100))}%;top:${Math.min(y, y0)}px`; }; g.onpointerleave = () => tip.style.display = "none"; s.append(g); });
  const lab = (l, t, text, r) => h("span", {class: "small mut", style: `position:absolute;left:${l}%;top:${t}px;transform:translate(${r ? "-100%" : "0"},-50%);white-space:nowrap`}, text);
  ticks(lo, hi || 1).forEach(v => wrap.append(lab(L / W * 100 - .8, Y(v), num(v + 0, 0), true))); wrap.append(lab(L / W * 100, H - 4, d[0].label)); if (d.length > 5) wrap.append(lab((L + d.length * w) / W * 100, H - 4, d.at(-1).label, true));
  return wrap;
}

/* ---------- Сделки ---------- */
let period = "month", unit = "day";
const pageTrades = root => {
  const body = h("div"); put(root, h("h1", {}, "Сделки"), body); let st = null, n = 0;
  const draw = () => { const p = st.periods[period], bd = [["", r => STRAT[r.name] || r.name], ["Сделок", r => r.n, "r"], ["Прибыльных", r => r.win_rate == null ? "—" : num(r.win_rate, 0) + "%", "r"], ["Результат", r => money(r.net), "r", r => sgn(r.net)]];
    put(body, h("div", {class: "panel"}, tabs({today: "Сегодня", week: "7 дней", month: "30 дней", all: "Всё время"}, period, k => { period = k; draw(); }), dl([["Сделок", p.n], ["Результат", money(p.net), sgn(p.net)], ["Прибыльных", p.win_rate == null ? "—" : num(p.win_rate, 0) + "%"], ["В среднем на сделку", rr(p.avg_r), sgn(p.avg_r)], ["Лучшая", money(p.best), sgn(p.best)], ["Худшая", money(p.worst), sgn(p.worst)]])),
      h("section", {}, h("div", {class: "inline", style: "justify-content:space-between"}, h("h2", {}, "Результат по периодам"), tabs({day: "Дни", week: "Недели", month: "Месяцы"}, unit, k => { unit = k; draw(); })), barChart(st.buckets[unit])),
      h("section", {}, h("h2", {}, "Открытые"), openTable(st.open)),
      h("section", {}, h("h2", {}, "Закрытые"), table([["Закрыта", r => when(r.closed)], ["Инструмент", r => r.symbol], ["Сделка", r => SIDE[r.side]], ["Стратегия", r => STRAT[r.strategy] || r.strategy], ["Результат", r => money(r.profit), "r", r => sgn(r.profit)], ["В рисках", r => r.risk ? rr(r.profit / r.risk) : "—", "r", r => sgn(r.profit)]], st.recent, "Закрытых сделок пока нет.")),
      st.by_symbol.length ? h("section", {class: "cols"}, h("div", {}, h("h2", {}, "По стратегиям"), table(bd, st.by_strategy, "")), h("div", {}, h("h2", {}, "По инструментам"), table(bd, st.by_symbol, ""))) : ""); };
  const load = () => api("/api/stats").then(r => { const ch = JSON.stringify(r) !== JSON.stringify(st); st = r; ch && draw(); }).catch(e => toast(e.message, true)); load();
  return {update() { if (++n % 5 === 0) load(); }};
};

/* ---------- Настройки ---------- */
const pageSettings = root => {
  const sec = (t, ...k) => h("section", {class: "panel", style: "margin-top:18px"}, h("h2", {}, t), ...k);
  const claude = h("div"), tg = h("div"), risk = h("div"), time = h("div"), term = h("div"), log = h("pre", {}, "…"); let kKey = null, tKey = null;
  const drawClaude = () => { const on = S.keys.ANTHROPIC_API_KEY; if (on === kKey) return; kKey = on;
    put(claude, on ? h("div", {class: "inline"}, h("span", {class: "pos"}, "Ключ добавлен."), btn("Заменить", () => { put(claude.firstChild, keyForm(() => { kKey = null; })); }), btn("Удалить", () => confirm("Удалить ключ? Без него бот не откроет ни одной сделки.") && api("/api/keys", {clear: ["ANTHROPIC_API_KEY"]}), "danger")) : keyForm(),
      h("label", {for: "model"}, "Модель"), h("select", {id: "model", onchange: e => saveCfg({model: e.target.value}).then(r => toast(r.message)).catch(x => toast(x.message, true))}, [["claude-haiku-5-5", "Haiku 5.5: самая дешёвая"], ["claude-sonnet-5-6", "Sonnet 5.6: стандартная"], ["claude-opus-5-6", "Opus 5.6: самая сильная и дорогая"]].map(([v, t]) => { const o = h("option", {value: v}, t); if (v === CFG.model) o.selected = true; return o; }))); };
  const drawTg = () => { const on = S.keys.TELEGRAM_BOT_TOKEN && S.keys.TELEGRAM_CHAT_ID; if (on === tKey) return; tKey = on;
    put(tg, on ? h("div", {class: "inline"}, h("span", {class: "pos"}, "Telegram подключён."), btn("Отправить проверку", () => api("/api/telegram/test", {})), btn("Подключить заново", () => { put(tg, tgForm()); }), btn("Отключить", () => confirm("Отключить уведомления?") && api("/api/keys", {clear: ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]}), "danger")) : tgForm()); };
  function drawRisk() {
    const f = {capital_cap: ["Капитал для расчёта", "Объём сделок считается от этой суммы, даже если на счёте больше.", 10], risk_per_trade_pct: ["Риск на одну сделку, %", "Сколько вы теряете, если сработал стоп.", .1], daily_loss_pct: ["Дневной лимит убытка, %", "При нём бот закрывает свои позиции и ждёт следующего дня.", .1], max_trades_per_day: ["Сделок в день, не больше", "", 1], max_open_positions: ["Одновременно открытых сделок", "", 1]}, v = {...CFG.risk}, sum = h("p", {class: "mut", style: "margin-top:14px"});
    const say = () => put(sum, `Сейчас это значит: до ${num(v.capital_cap * v.risk_per_trade_pct / 100)} риска на сделку и до ${num(v.capital_cap * v.daily_loss_pct / 100)} убытка в день.`); say();
    put(risk, h("div", {class: "cols"}, Object.entries(f).map(([k, [t, hint, step]]) => h("div", {}, h("label", {for: k}, t), h("input", {id: k, type: "number", step, min: 0, value: v[k], oninput: e => { v[k] = Number(e.target.value); say(); }}), hint ? h("div", {class: "small mut"}, hint) : ""))), sum, h("div", {class: "btns"}, btn("Сохранить", () => saveCfg({risk: v}), "pri")));
  }
  function drawTime() {
    const off = -new Date().getTimezoneOffset(), toL = t => { const [H, M] = t.split(":").map(Number), x = (H * 60 + M + off + 2880) % 1440; return String(x / 60 | 0).padStart(2, "0") + ":" + String(x % 60).padStart(2, "0"); }, toU = t => { const [H, M] = t.split(":").map(Number), x = (H * 60 + M - off + 2880) % 1440; return String(x / 60 | 0).padStart(2, "0") + ":" + String(x % 60).padStart(2, "0"); };
    const set = l => saveCfg({schedule_utc: l}).then(r => { drawTime(); return r; }), i = h("input", {type: "time", value: "15:00", "aria-label": "Новое время"});
    put(time, h("div", {class: "chips", style: "margin-bottom:12px"}, [...CFG.schedule_utc].map(t => [toL(t), t]).sort().map(([l, u]) => btn(l + "  ×", () => { if (CFG.schedule_utc.length < 2) throw new Error("Нужна хотя бы одна проверка."); return set(CFG.schedule_utc.filter(x => x !== u)); }, "", {"aria-label": "Убрать " + l}))), h("div", {class: "inline", style: "justify-content:flex-start"}, i, btn("Добавить время", () => { const u = toU(i.value); if (CFG.schedule_utc.includes(u)) throw new Error("Такое время уже есть."); return set([...CFG.schedule_utc, u]); })));
    i.style.flex = "0 0 130px";
  }
  api("/api/terminals").then(r => put(term, r.items.length ? [h("label", {for: "term", style: "margin-top:0"}, "Какой MetaTrader 5 использовать"), h("select", {id: "term", style: "max-width:100%", onchange: e => saveCfg({terminal: e.target.value}).then(x => toast(x.message)).catch(x => toast(x.message, true))}, [["", "Определять автоматически"], ...r.items.map(p => [p, p.split(/[\\/]/).slice(-2)[0]])].map(([v, t]) => { const o = h("option", {value: v}, t); if (v === CFG.terminal) o.selected = true; return o; }))] : h("p", {class: "mut"}, "MetaTrader 5 на этом компьютере не найден в обычных папках."))).catch(() => {});
  const box = h("details", {class: "panel", style: "margin-top:18px", ontoggle: () => box.open && loadLog()}, h("summary", {}, "Для диагностики"), log, h("div", {class: "btns"}, btn("Обновить журнал", () => loadLog()), btn("Открыть папку с данными", () => api("/api/open", {what: "folder"})), btn("Завершить бота принудительно", () => confirm("Используйте, только если обычное выключение не помогает: ордер может прерваться на полпути. Завершить?") && api("/api/bot/kill", {}), "danger")));
  const loadLog = async () => { const r = await api("/api/log"); log.textContent = r.lines.join("\n") || "Журнал пуст."; log.scrollTop = log.scrollHeight; };
  put(root, h("h1", {}, "Настройки"), sec("Claude", claude), sec("Telegram", tg), sec("Риск", risk), sec("Время проверок", h("p", {class: "mut"}, "По часам этого компьютера. Больше проверок не значит больше прибыли."), time), sec("MetaTrader 5", term), box);
  drawRisk(); drawTime();
  return {update() { drawClaude(); drawTg(); }};
};

/* ---------- Каркас ---------- */
const PAGES = {home: ["Главная", pageHome], symbols: ["Инструменты", pageSymbols], strat: ["Стратегии", pageStrat], trades: ["Сделки", pageTrades], settings: ["Настройки", pageSettings]};
function go(p) {
  page = p; put($("#menu"), Object.entries(PAGES).map(([k, [t]]) => h("button", {type: "button", class: k === p ? "on" : "", ...(k === p ? {"aria-current": "page"} : {}), onclick: () => go(k)}, t)));
  const root = h("div"); put($("#page"), root); view = PAGES[p][1](root) || {}; window.scrollTo(0, 0); if (view.update && S) view.update();
}
let bannerKey = "";
function banner() {
  const c = S.config, m = S.mt5, key = [c.error, S.restart_needed, c.mode, m.demo].join("|"); if (key === bannerKey) return; bannerKey = key;
  const md = $("#mode"); md.textContent = c.error ? "ошибка настроек" : c.mode === "live" ? "реальный счёт" : "демо-счёт"; md.className = c.mode === "live" || c.error ? "live" : "";
  put($("#banner"), c.error ? h("div", {class: "note bad"}, h("span", {}, "Файл config.yaml повреждён: " + c.error), btn("Открыть папку", () => api("/api/open", {what: "folder"}))) : "", c.mode === "live" ? h("div", {class: "note bad"}, h("span", {}, "Включён реальный счёт: бот торгует настоящими деньгами.")) : "",
    c.mode === "demo" && m.demo === false ? h("div", {class: "note bad"}, h("span", {}, "В MetaTrader 5 открыт реальный счёт, а бот работает только с демо. Войдите в демо-счёт.")) : "",
    S.restart_needed ? h("div", {class: "note warn"}, h("span", {}, "Настройки изменены. Бот увидит их после перезапуска."), btn("Перезапустить бота", b => { b.textContent = "Перезапускаю…"; return api("/api/bot/restart", {}).finally(() => bannerKey = ""); }, "pri")) : "");
}
let fails = 0, busy = false;
async function refresh() {
  if (busy) return; busy = true;
  try { S = await api("/api/state"); fails = 0; if (!S.config.risk) S.config = {...S.config, risk: {}, symbols: []}; banner(); if (view && view.update) view.update(); }
  catch (e) { if (++fails > 1) { bannerKey = ""; put($("#banner"), h("div", {class: "note bad"}, e.message)); } }
  busy = false;
}
(async () => { try { await loadCfg(); } catch (e) { toast(e.message, true); } await refresh(); if (CFG) go("home"); (function loop() { setTimeout(async () => { await refresh(); loop(); }, S && S.launch.busy ? 800 : 3000); })(); })();
