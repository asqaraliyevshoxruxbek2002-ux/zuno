# Zuno

Do'stlarni aniq joyida, atrofdagi begonalarni 400 metrgacha noaniqlik bilan ko'rsatadigan Telegram Mini App.

## Ishga tushirish

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m app.main
```

`.env` bo'lmasa, ilova demo rejimda ochiladi: http://127.0.0.1:8000

## Telegramga ulash

1. @BotFather'da `/newbot` orqali bot oching.
2. `.env.example` nusxasini `.env` deb saqlang va `BOT_TOKEN` ni yozing.
3. 8000-portni HTTPS manzil bilan tashqariga chiqaring (tunnel yoki server) va `WEBAPP_URL` ga yozing.
4. Shikoyatlarni olish uchun `ADMIN_ID` ga o'z Telegram ID raqamingizni yozing va botga `/start` bosing.
5. Dasturni qayta ishga tushiring. Botda "Xarita" tugmasi paydo bo'ladi.

## Doimiy server (Linux, Docker)

Kerak: Docker o'rnatilgan server va unga yo'naltirilgan domen (A yozuvi), 80 va 443-portlar ochiq.

1. Loyihani serverga ko'chiring (`.venv` va `data` kerak emas).
2. Serverda `.env` yarating: `BOT_TOKEN`, `ADMIN_ID` va `DOMAIN` (masalan `wlink.example.uz`).
3. Kompyuterdagi botni to'xtating: bitta token bilan ikkita bot birga ishlay olmaydi.
4. `docker compose up -d --build`

Hozirgi foydalanuvchilarni ham ko'chirish uchun, bot to'xtagan holda `data/wlink.db` ni serverga oling:

```bash
docker compose create app
docker compose cp wlink.db app:/srv/data/wlink.db
docker compose run --rm --user root app chown wlink /srv/data/wlink.db
docker compose up -d
```

Zaxira nusxa: `docker compose cp app:/srv/data ./zaxira`. Loglar: `docker compose logs -f app`.

## Boshqaruv paneli

```powershell
.venv\Scripts\python -m app.admin
```

Keyin shu kompyuterda http://127.0.0.1:8001 ni oching. Panel internetga chiqmaydi va parol so'ramaydi: bu portni tunnel yoki domenga ulamang. Telegram username va ID ko'rinadi, joylashuv ko'rsatilmaydi.

## Test

```powershell
.venv\Scripts\python -m pytest
```

## Maxfiylik qoidalari

- Begonalarga faqat xiralashtirilgan joy yuboriladi (`app/privacy.py`).
- Aniq joy faqat do'stlarga yuboriladi. Ilova bu haqda xabar beradi. Botga /yashirin yozilsa, joylashuv bazadan darhol o'chadi, /ochirish hamma ma'lumotni o'chiradi.
- Joylashuv tarixi yo'q, oxirgi joylashuv 24 soatdan keyin o'chadi.
- Username faqat so'rov qabul qilingandan keyin ko'rinadi.
- "Faqat do'stlarga" rejimida odamni faqat do'stlari ko'radi, u ham faqat do'stlarini ko'radi.
- Xaritada odatda faqat do'stlar turadi. "Atrofni ko'rish" bosilsa, 4 km ichidagi ko'rinishni yoqqan odamlar ham chiqadi.
- Har kim o'ziga Zuno ID tanlashi shart. Qidiruv faqat shu ID bo'yicha ishlaydi, Telegram username qidiruvda chiqmaydi.
- Do'stlik ikki tomon roziligi bilan bo'ladi. Taklif havolasi bir martalik va 7 kun amal qiladi.
- Profilni kim ko'rgani hech kimga aytilmaydi, faqat shu haftadagi soni chiqadi (har dushanba 00:00 da, Toshkent vaqti, nolga tushadi).
- Odamning do'stlari ro'yxatini (ism va Zuno ID) uning profilini ocha oladigan hamma ko'radi. Joylashuv va Telegram username berilmaydi.
- Profil rasmi qayta yoziladi (suratdagi GPS o'chadi) va faqat xaritada sizni ko'ra oladiganlarga beriladi.
- Uch xil odam shikoyat qilsa, hisob admin tiklaguncha to'xtatiladi.

## Fayllar

- `app/api.py`: Mini App uchun API
- `app/bot.py`: bot, Live Location va yozish so'rovlari
- `app/db.py`: SQLite bazasi
- `web/`: xarita sahifasi
- `app/admin.py`, `admin/`: boshqaruv paneli
