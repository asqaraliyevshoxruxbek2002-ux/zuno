import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID") or 0)
PORT = int(os.getenv("PORT") or 8000)
ADMIN_PORT = int(os.getenv("ADMIN_PORT") or 8001)  # boshqaruv paneli, faqat 127.0.0.1

# Token yo'q bo'lsa demo rejim: Telegram tekshiruvi o'rniga soxta foydalanuvchi.
DEV_MODE = not BOT_TOKEN
# Demo rejim hech qachon tashqariga ochilmaydi.
HOST = "127.0.0.1" if DEV_MODE else (os.getenv("HOST") or "127.0.0.1")
# Soxta odamlar haqiqiy bazaga tushmasligi uchun demo rejimning bazasi alohida.
DB_PATH = str(ROOT / "data" / "demo.db") if DEV_MODE else (
    os.getenv("DB_PATH") or str(ROOT / "data" / "wlink.db")
)

BLUR_RADIUS_M = 400        # odam shu radiusli doira ichida bo'ladi
MAX_ERROR_M = 500           # bundan noaniq joylashuv olinmaydi (web/app.js da ham bor)
SEARCH_RADIUS_M = 4_000    # "Atrofni ko'rish" masofasi
ONLINE_SEC = 120
LOCATION_TTL_SEC = 24 * 3600
INIT_DATA_TTL_SEC = 24 * 3600
REQUESTS_PER_DAY = 10
REPORTS_TO_SUSPEND = 3
INVITE_TTL_SEC = 7 * 24 * 3600
INVITES_PER_DAY = 30
FRIEND_REQUESTS_PER_DAY = 20
RESERVED_HANDLES = {"admin", "zuno", "zuno_admin", "zuno_bot", "zuno_support", "support", "telegram", "yordam", "moderator"}
VIEW_REPEAT_SEC = 600       # bir odamning qayta ochishi shu vaqtda bir marta sanaladi
