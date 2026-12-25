# AI trader: Claude Code uchun qoidalar

Foydalanuvchi yangi boshlovchi va o'zbekcha (lotin) yozadi. Unga o'zbekcha, qisqa javob bering. Loyiha tavsifi: README.md.
"O'rnat" deyilsa SETUP_TASK.md ni bajaring.

## Buzilmaydigan qoidalar
- `config.yaml` da `mode: demo` qoladi. `live` ga faqat foydalanuvchi o'zi o'tkazadi.
- Xavf limitlarini, `live_gate` ni, `trader/risk.py` tekshiruvlarini va demo/real himoyasini yumshatmang.
- MT5 login/parolini so'ramang, yozmang, saqlamang. Foydalanuvchi terminalga o'zi kiradi.
- `.env` ni o'qimang va chiqarmang. API kalitni foydalanuvchi faylga o'zi yozadi, chatga emas.
- `python -m trader once` va `run` order yuborishi mumkin: ularni faqat foydalanuvchi aniq so'rasa ishga tushiring.
- Ko'prik faqat 127.0.0.1 da ishlaydi. Portni tashqariga ochmang.
- Kod o'zgarsa `python -m pytest -q` to'liq o'tishi kerak. Testni o'tkazish uchun testni yumshatmang.
- Backtest natijasini chiroyli qilish uchun parametr tanlamang. Natija yomon bo'lsa, shunday deb ayting.
- Ilovadagi "Запустить" (`/api/launch`) ham botni ishga tushiradi: foydalanuvchi so'ramasa bosmang.
- Ilova, Telegram va Claude matnlari rus tilida. Kod izohlari o'zbekcha.
- Ilova `mode`, `live_gate` va `LIVE_CONFIRM_ACCOUNT` ni o'zgartira olmasligi kerak (`dashboard/settings.py`, `envfile.py`).
- Ko'prik (mt5linux) orqali `mt5.shutdown()` chaqirmang: bot bilan umumiy ulanish uziladi (`dashboard/session.py`).
