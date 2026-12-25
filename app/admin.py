"""Boshqaruv paneli. Ishga tushirish: python -m app.admin

Faqat shu kompyuterda ochiladi (127.0.0.1) va botdan alohida portda ishlaydi,
shuning uchun bot tunneli yoki domeni orqali unga kirib bo'lmaydi.
Odamlarning joylashuvi bu yerda ko'rsatilmaydi.
"""
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, db

HOUR, DAY = 3600, 86400
PERIODS = {"24h": (24, HOUR), "10d": (10, DAY), "30d": (30, DAY)}
PAGE = 50


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.connect(config.DB_PATH)
    yield
    db.con.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def only_local(request: Request, call_next):
    # Boshqa sayt o'z domenini 127.0.0.1 ga yo'naltirib, panelni o'qiy olmasin.
    if request.headers.get("host") not in (f"127.0.0.1:{config.ADMIN_PORT}", f"localhost:{config.ADMIN_PORT}"):
        return JSONResponse({"detail": "Faqat shu kompyuterdan"}, 403)
    response = await call_next(request)
    response.headers.update({
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
    })
    return response


def count(sql: str, *args) -> int:
    return db.one(sql, *args)[0]


def buckets(n: int, size: int) -> list[int]:
    """Oxirgi n ta soat yoki kun boshlanish vaqtlari (Toshkent vaqti bo'yicha tekislangan)."""
    last = (db.now() + db.TASHKENT_SEC) // size * size - db.TASHKENT_SEC
    return [last - size * i for i in reversed(range(n))]


@app.get("/api/overview")
async def overview(period: str = "24h"):
    if period not in PERIODS:
        raise HTTPException(400, "Noma'lum davr")
    n, size = PERIODS[period]
    starts = buckets(n, size)
    begin, length = starts[0], n * size
    series = {"on": [0] * n, "off": [0] * n}
    for kind, i, amount in db.con.execute(
            "SELECT kind, (at-?)/? AS i, COUNT(*) FROM events WHERE at>=? GROUP BY kind, i", (begin, size, begin)):
        if kind in series and i < n:
            series[kind][i] += amount
    since = int(db.one("SELECT value FROM meta WHERE key='events_since'")["value"])
    previous = None
    if since <= begin - length:  # oldingi davr to'liq yozilgan bo'lsagina taqqoslanadi
        previous = {k: count("SELECT COUNT(*) FROM events WHERE kind=? AND at>=? AND at<?", k, begin - length, begin)
                    for k in series}

    days = buckets(30, DAY)
    joined = [0] * 30
    for i, amount in db.con.execute(
            "SELECT (joined_at-?)/? AS i, COUNT(*) FROM users WHERE joined_at>=? GROUP BY i", (days[0], DAY, days[0])):
        if i < 30:
            joined[i] += amount
    now = db.now()
    return {
        "users": count("SELECT COUNT(*) FROM users"),
        "users_week": count("SELECT COUNT(*) FROM users WHERE joined_at>?", now - 7 * DAY),
        "visible": count("SELECT COUNT(*) FROM users WHERE visible=1"),
        "online": count("SELECT COUNT(*) FROM users WHERE seen_at>=?", now - config.ONLINE_SEC),
        "active_today": count("SELECT COUNT(*) FROM activity WHERE day=?", db.today()),
        "friendships": count("SELECT COUNT(*) FROM friends") // 2,
        "friend_requests": count("SELECT COUNT(*) FROM friend_requests WHERE status='pending'"),
        "visibility": {"starts": starts, **series, "previous": previous, "since": since},
        "joined": {"starts": days, "values": joined},
        "requests": count("SELECT COUNT(*) FROM requests"),
        "requests_accepted": count("SELECT COUNT(*) FROM requests WHERE status='accepted'"),
        "reports": count("SELECT COUNT(DISTINCT target_id) FROM reports"),
        "suspended": count("SELECT COUNT(*) FROM users WHERE suspended=1"),
    }


USER_FIELDS = (
    "SELECT u.pub AS id, u.id AS tg_id, u.username, u.name, u.handle, u.joined_at, u.seen_at, u.visible, u.suspended, "
    "(SELECT COUNT(*) FROM friends f WHERE f.user_id=u.id) AS friends, "
    "(SELECT COUNT(*) FROM reports r WHERE r.target_id=u.id) AS reports, "
    "(SELECT MAX(created_at) FROM reports r WHERE r.target_id=u.id) AS reported_at FROM users u ")


@app.get("/api/users")
async def users(q: str = "", page: int = 0):
    text = q.strip().lstrip("@")[:40]
    like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    where = ("WHERE u.name LIKE ? ESCAPE '\\' OR u.handle LIKE ? ESCAPE '\\' "
             "OR u.username LIKE ? ESCAPE '\\' OR CAST(u.id AS TEXT)=? ")
    match = (like, like, like, text)
    rows = db.con.execute(USER_FIELDS + where + "ORDER BY u.joined_at DESC, u.id LIMIT ? OFFSET ?",
                          (*match, PAGE, max(page, 0) * PAGE)).fetchall()
    return {"total": count("SELECT COUNT(*) FROM users u " + where, *match), "page_size": PAGE,
            "users": [dict(r) for r in rows]}


@app.get("/api/reports")
async def reports():
    rows = db.con.execute(USER_FIELDS + "WHERE u.suspended=1 OR u.id IN (SELECT target_id FROM reports) "
                                        "ORDER BY reports DESC, reported_at DESC LIMIT 200").fetchall()
    return {"limit": config.REPORTS_TO_SUSPEND, "users": [dict(r) for r in rows]}


class SuspendIn(BaseModel):
    id: str = Field(max_length=32)
    on: bool


def own_page(x_zuno_admin: str = Header(default="")):
    # Begona sayt bu sarlavhani qo'sha olmaydi, demak so'rov panelning o'zidan kelgan.
    if x_zuno_admin != "1":
        raise HTTPException(403, "Ruxsat yo'q")


@app.post("/api/suspend", dependencies=[Depends(own_page)])
async def suspend(body: SuspendIn):
    user = db.by_pub(body.id)
    if user is None:
        raise HTTPException(404, "Foydalanuvchi topilmadi")
    db.set_suspended(user["id"], body.on)
    return {"ok": True}


async def probe(url: str) -> dict:
    begin = time.monotonic()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as session:
            async with session.get(url) as r:
                return {"ok": r.status == 200, "ms": round((time.monotonic() - begin) * 1000)}
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return {"ok": False, "ms": None}


@app.get("/api/server")
async def server():
    path = Path(config.DB_PATH)
    return {
        "app": await probe(f"http://127.0.0.1:{config.PORT}/"),
        "public": await probe(config.WEBAPP_URL) if config.WEBAPP_URL else None,
        "db_bytes": sum(p.stat().st_size for p in path.parent.glob(path.name + "*")),
        "disk_free": shutil.disk_usage(path.parent).free,
        "last_seen": db.one("SELECT MAX(seen_at) FROM users")[0],
        "admin_id": bool(config.ADMIN_ID),
    }


app.mount("/", StaticFiles(directory=config.ROOT / "admin", html=True))

if __name__ == "__main__":
    print(f"Boshqaruv paneli: http://127.0.0.1:{config.ADMIN_PORT}")
    uvicorn.run(app, host="127.0.0.1", port=config.ADMIN_PORT, proxy_headers=False)
