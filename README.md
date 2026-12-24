# AI trader (MT5 + Claude + trading-skills)

Standart holatda **faqat demo hisobda** savdo qiladi. Foyda kafolatlanmaydi.

## Qanday ishlaydi

1. Kod jadval bo'yicha (kuniga 7 marta) H1/H4 shamlarini o'qiydi va 3 ta strategiya bo'yicha nomzod qidiradi.
2. Xavf qo'riqchisi (`trader/risk.py`) hajm va limitlarni tekshiradi.
3. Nomzod qolsa, Claude `skills/` asosida tasdiqlaydi yoki rad etadi. Claude narx, stop yoki lotni o'zgartira olmaydi. Nomzod ham, ochiq pozitsiya ham bo'lmasa Claude chaqirilmaydi.
4. Order stop va maqsad bilan birga yuboriladi.
5. Har daqiqada limitlar tekshiriladi. Kunlik limit urilsa, bot o'z pozitsiyalarini yopadi va ertagacha to'xtaydi.

`position-sizing` skilli o'rniga hajmni kod hisoblaydi, chunki bu aniq arifmetika.

## 1. O'rnatish (Ubuntu)

```bash
sudo apt install python3-venv
cd ai-trader
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env     # ANTHROPIC_API_KEY ni yozing
python -m pytest -q                        # hammasi o'tishi kerak
```

## 2. MT5 va ko'prik (Wine)

1. MT5'ni Wine'da oching va **demo** hisobga o'zingiz kiring. Parolni saqlashni belgilang.
2. MT5'da **Algo Trading** tugmasini yoqing.
3. `mt5server.exe` ni https://github.com/lucas-campagna/mt5linux/releases dan yuklang va MT5 turgan Wine prefiksida ishga tushiring:

```bash
wine mt5server.exe --host 127.0.0.1 --port 18812
```

**`--host 127.0.0.1` ni tashlab ketmang.** Usiz ko'prik butun tarmoqqa ochiladi va parolsiz har kim hisobingizda order bera oladi.

## 3. Tekshirish

```bash
python -m trader doctor
```

`KAPITAL YETMAYDI` chiqsa, 1% xavf bilan bu instrumentda bitim ochilmaydi. `XATO` chiqsa, instrument nomini MT5'dagi nomga moslab `config.yaml` da tuzating (masalan `EURUSD.m`).

## 4. Backtest

```bash
python -m trader backtest
```

Strategiyalar hali real narxlarda sinalmagan, birinchi haqiqiy sinov shu. "ISBOTLANMAGAN" chiqsa real pulga o'tmang. Zarar keltirayotgan strategiyani `config.yaml` da `false` qiling. Lekin sozlamani natija chiroyli bo'lguncha o'zgartiraverish aldamchi natija beradi.

## 5. Demo'da ishga tushirish

```bash
python -m trader once      # bitta tekshiruv
python -m trader run       # doimiy ishlash
python -m trader status    # holat va so'nggi bitimlar
python -m trader review    # Claude bilan bitimlar tahlili
python -m trader stop      # yangi bitimlarni to'xtatish (--close: pozitsiyalarni ham yopish)
python -m trader resume    # davom ettirish
```

Kompyuter uxlab qolmasligi kerak. Bot o'chsa, stop va maqsadlar brokerda qoladi, lekin kunlik limit nazorati ishlamaydi.
Botga alohida hisob ajrating: qo'lda qilingan bitim, pul kiritish va yechish limit hisobini buzadi.

## 6. Real hisob

Uchala shart bajarilmasa bot real hisobda ishga tushmaydi:
kamida 14 kun demo, kamida 20 ta yopilgan demo bitim, `.env` da `LIVE_CONFIRM_ACCOUNT=<hisob raqami>`.
Shundan keyin `config.yaml` da `mode: live` qilinadi. 20 ta bitim tizim xatosiz ishlashini ko'rsatadi, foydali ekanini isbotlashga kamlik qiladi.

## 7. Dashboard ilovasi (Windows va Linux)

Tayyor o'rnatuvchilar [Releases](../../releases) sahifasida: Windows uchun `AITrader-Setup-*.exe`, Linux uchun `ai-trader-linux-x86_64.tar.gz`.

Ilova bir oynada ko'rsatadi: MT5 ulanganmi, bot ishlayaptimi, keyingi tekshiruv qachon, bugungi limitlar, kunlik/haftalik/oylik statistika, ochiq va yopilgan bitimlar. **Start / Stop / Resume** tugmalari botni boshqaradi, **Sozlamalar** bo'limida `ANTHROPIC_API_KEY`, Telegram token va chat ID kiritiladi.

- Ilova faqat `127.0.0.1` da ishlaydi. Har so'rovda Host, Origin va tasodifiy token tekshiriladi.
- Kalitlar shu kompyuterdagi `.env` faylga yoziladi (Windows: `%APPDATA%\AITrader`, Linux: `~/.local/share/ai-trader`) va ilovada qayta ko'rsatilmaydi. Fayl oddiy matn: kompyuteringizga boshqa odam kirsa, o'qiy oladi.
- Ilova `config.yaml` dagi `mode` ni o'zgartirmaydi va `LIVE_CONFIRM_ACCOUNT` ni yozmaydi: real rejim faqat qo'lda yoqiladi.
- Oynani yopsangiz bot ishlashda davom etadi. Uni to'xtatish uchun Stop (yangi bitimlar yo'q, qo'riqchi ishlaydi) yoki "Jarayonni o'chirish" ni bosing.
- Windows'da MT5 terminal ochiq va DEMO hisobga kirilgan bo'lishi kerak. Linux'da Wine va ko'prik (2-bo'lim) kerak.
- O'rnatuvchi kod imzosiz: Windows SmartScreen "Unknown publisher" deb ogohlantirishi mumkin.

Dasturchilar uchun: `python -m trader.dashboard` (rivojlantirish rejimi), yig'ish: `pip install -r requirements-build.txt && pyinstaller packaging/aitrader.spec`. `v1.0.0` kabi tag push qilinsa, GitHub Actions o'zi yig'ib Release yaratadi.
