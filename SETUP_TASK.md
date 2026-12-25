# Topshiriq: AI trader muhitini o'rnatish (Ubuntu + Wine)

Avval CLAUDE.md va README.md ni o'qing. Qadamlarni tartib bilan bajaring, har biridan keyin natijani tekshiring.
Nimadir allaqachon o'rnatilgan bo'lsa, qayta o'rnatmang. `sudo` kerak bo'lsa, buyruq va sababini ko'rsating;
parolni foydalanuvchi terminalda o'zi kiritadi. Wine yoki tizimni foydalanuvchi roziligisiz yangilamang, o'chirmang.

1. **Holat.** `lsb_release -d`, `python3 --version` (3.10+), `wine --version`, bo'sh joy (kamida 5 GB).
   `~/.wine` va `~/.mt5` ichida `terminal64.exe` bor-yo'qligini qidiring. Topilsa o'sha prefiksni ishlating.
   Boshqa dasturlar turgan `~/.wine` ga MT5 o'rnatmang: yangi prefiks `~/.mt5` bo'ladi.
2. **Python.** `.venv` yarating, `pip install -r requirements.txt`, keyin `python -m pytest -q`. Hamma test o'tishi kerak.
3. **.env.** Fayl yo'q bo'lsa `.env.example` dan nusxa oling, `chmod 600 .env`. Kalitni foydalanuvchi keyin o'zi yozadi.
4. **MT5.** Yo'q bo'lsa `WINEPREFIX=~/.mt5` da o'rnating. O'rnatuvchini faqat broker saytidan (FXPro, Amana) yoki
   MetaQuotes'ning rasmiy https://www.metatrader5.com saytidagi havoladan oling.
5. **Ko'prik.** https://github.com/lucas-campagna/mt5linux/releases dan `mt5server.exe` ni `vendor/` ga yuklang.
   Reliz sahifasidagi SHA-256 (digest) bilan `sha256sum` ni solishtiring. Mos kelmasa ishlatmang va to'xtang.
6. **Foydalanuvchi qadami: shu yerda to'xtang.** Undan so'rang: MT5'ni ochsin, DEMO hisobga o'zi kirsin, parolni
   saqlashni belgilasin, Algo Trading'ni yoqsin, `.env` ga ANTHROPIC_API_KEY yozsin. "Tayyor" deguncha kuting.
7. **Ulanish.** `scripts/bridge.sh` ni alohida jarayonda ishga tushiring (prefiks boshqa bo'lsa `MT5_WINEPREFIX`).
   `ss -ltn` da 18812 faqat 127.0.0.1 da ekanini tekshiring. Keyin `python -m trader doctor`.
   - Hisob REAL chiqsa, to'xtang va foydalanuvchiga ayting.
   - Instrument topilmasa, MT5'dagi aniq nomini topib `config.yaml` dagi `name` ni tuzating.
   - Yangiliklar OLINMADI chiqsa, sababini ayting; filtrni o'chirib qo'ymang.
8. **Backtest.** `python -m trader backtest`.
9. **Hisobot.** O'zbekcha: nima o'rnatildi, nima ishlamadi, `doctor` va `backtest` natijasi to'liq.
   Botni ishga tushirmang: `python -m trader run` ni foydalanuvchi o'zi boshlaydi.
