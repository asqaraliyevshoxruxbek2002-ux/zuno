import re
import time
from datetime import datetime, timezone

from aiogram.utils.web_app import safe_parse_webapp_init_data
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import bot, config, db, photos

router = APIRouter(prefix="/api")
_last_call: dict[tuple[int, str], float] = {}


class Point(BaseModel):
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)
    accuracy: float | None = Field(default=None, ge=0, le=1e7)


class SyncIn(BaseModel):
    point: Point | None = None
    around: bool = False


class VisibleIn(BaseModel):
    on: bool
    adult: bool = False


class AudienceIn(BaseModel):
    friends_only: bool


class ExactIn(BaseModel):
    on: bool


class HandleIn(BaseModel):
    handle: str = Field(max_length=40)


class SearchIn(BaseModel):
    text: str = Field(max_length=40)


class TargetIn(BaseModel):
    id: str = Field(max_length=32)


def current_user(x_init_data: str = Header(default="")):
    if config.DEV_MODE:
        return db.upsert_user(1, "Demo", None)
    try:
        data = safe_parse_webapp_init_data(config.BOT_TOKEN, x_init_data)
    except ValueError:
        raise HTTPException(401, "Ilovani Telegram ichidan oching")
    age = (datetime.now(timezone.utc) - data.auth_date).total_seconds()
    if data.user is None or age > config.INIT_DATA_TTL_SEC:
        raise HTTPException(401, "Sessiya eskirgan, ilovani qayta oching")
    return db.upsert_user(data.user.id, data.user.first_name, data.user.username)


def throttle(uid: int, action: str, seconds: float) -> None:
    key, t = (uid, action), time.monotonic()
    if t - _last_call.get(key, -1e9) < seconds:
        raise HTTPException(429, "Biroz kuting")
    if len(_last_call) > 50_000:
        _last_call.clear()
    _last_call[key] = t


def find_target(user, pub: str):
    target = db.by_pub(pub)
    if not target or target["id"] == user["id"] or db.is_blocked(user["id"], target["id"]):
        raise HTTPException(404, "Foydalanuvchi topilmadi")
    return target


def profile(user) -> dict:
    circle = None if user["lat"] is None else {"lat": user["lat"], "lon": user["lon"]}
    # O'z aniq joyi, faqat egasining o'ziga: jonli joylashuv yoqiq bo'lsa, ilova joyni qayta so'ramaydi.
    spot = None if user["exact_lat"] is None else {"lat": user["exact_lat"], "lon": user["exact_lon"]}
    return {
        "live": (user["live_until"] or 0) > time.time(), "spot": spot,
        "id": user["pub"], "name": user["name"], "handle": user["handle"], "photo": db.photo_id(user["id"]), "visible": bool(user["visible"]), "suspended": bool(user["suspended"]),
        "friends_only": bool(user["friends_only"]),
        "exact": None if user["exact"] is None else bool(user["exact"]),  # None: hali xabar berilmagan
        "friends": db.friend_list(user["id"]), "views": user["views"], "joined_at": user["joined_at"], "circle": circle,
    }


@router.post("/sync")
async def sync(body: SyncIn, user=Depends(current_user)):
    """Joylashuvni yangilaydi va atrofdagilarni qaytaradi."""
    uid = user["id"]
    throttle(uid, "sync", 1)
    db.touch(uid)
    state = db.save_location(uid, body.point.lat, body.point.lon, body.point.accuracy) if body.point else None
    user = db.get_user(uid)
    people = []
    # O'zi ko'rinmaydigan odam boshqalarni ham ko'rmaydi.
    if user["visible"] and not user["suspended"] and user["handle"]:
        if body.point:
            people = db.nearby(uid, body.point.lat, body.point.lon, body.around)
        elif user["lat"] is not None:
            people = db.nearby(uid, user["lat"], user["lon"], body.around)
    return {"me": profile(user), "state": state, "people": people, "radius": config.BLUR_RADIUS_M,
            "range": config.SEARCH_RADIUS_M}


@router.post("/visible")
async def visible(body: VisibleIn, user=Depends(current_user)):
    if body.on:
        if user["suspended"]:
            raise HTTPException(403, "Hisobingiz shikoyatlar sabab to'xtatilgan")
        if not user["handle"]:
            raise HTTPException(400, "Avval Zuno ID tanlang")
        if not (body.adult or user["adult"]):
            raise HTTPException(400, "18 yoshga to'lganingizni tasdiqlang")
    db.set_visible(user["id"], body.on)
    return {"me": profile(db.get_user(user["id"]))}


def clean_handle(text: str) -> str:
    return text.strip().lstrip("@").lower()


@router.post("/handle")
async def set_handle(body: HandleIn, user=Depends(current_user)):
    throttle(user["id"], "handle", 1)
    handle = clean_handle(body.handle)
    if not re.fullmatch(r"[a-z][a-z0-9_]{3,19}", handle):
        raise HTTPException(400, "ID 4-20 belgi bo'lsin: lotin harfi bilan boshlansin, ichida harf, raqam va _ bo'lishi mumkin")
    if handle in config.RESERVED_HANDLES or not db.set_handle(user["id"], handle):
        raise HTTPException(409, "Bu ID band, boshqasini tanlang")
    return {"me": profile(db.get_user(user["id"]))}


@router.post("/search")
async def search(body: SearchIn, user=Depends(current_user)):
    throttle(user["id"], "search", 0.3)
    text = clean_handle(body.text)
    if user["suspended"] or not user["handle"] or not re.fullmatch(r"[a-z0-9_]{3,20}", text):
        return {"people": []}
    return {"people": db.search(user["id"], text)}


@router.post("/friend")
async def add_friend(body: TargetIn, user=Depends(current_user)):
    """Do'stlik taklifi. U odam avval taklif yuborgan bo'lsa, darrov do'st bo'ladi."""
    uid = user["id"]
    throttle(uid, "friend", 1)
    target = find_target(user, body.id)
    if user["suspended"] or target["suspended"] or not user["handle"]:
        raise HTTPException(403, "Hozir taklif yuborib bo'lmaydi")
    now_is = db.relation(uid, target["id"])
    if now_is == "incoming":
        db.befriend(uid, target["id"])
        await bot.send_friend_accepted(target, user)
        return {"relation": "friend"}
    if now_is:
        return {"relation": now_is}
    if db.friend_requests_today(uid) >= config.FRIEND_REQUESTS_PER_DAY:
        raise HTTPException(429, "Bugungi takliflar tugadi")
    rid = db.create_friend_request(uid, target["id"])
    if not config.DEV_MODE and not await bot.send_friend_request(rid, user, target):
        db.delete_friend_request(rid)
        raise HTTPException(502, "Bu odamga bot orqali xabar yetkazib bo'lmadi")
    return {"relation": "sent"}


@router.post("/audience")
async def audience(body: AudienceIn, user=Depends(current_user)):
    db.set_friends_only(user["id"], body.friends_only)
    return {"me": profile(db.get_user(user["id"]))}


@router.post("/exact")
async def exact(body: ExactIn, user=Depends(current_user)):
    """Do'stlar aniq joyni ko'rishini yoqadi yoki o'chiradi."""
    db.set_exact(user["id"], body.on)
    return {"me": profile(db.get_user(user["id"]))}


@router.post("/invite")
async def invite(user=Depends(current_user)):
    throttle(user["id"], "invite", 1)
    if user["suspended"]:
        raise HTTPException(403, "Hisobingiz shikoyatlar sabab to'xtatilgan")
    if db.invites_today(user["id"]) >= config.INVITES_PER_DAY:
        raise HTTPException(429, "Bugungi takliflar tugadi")
    username = await bot.username()
    if username is None:
        raise HTTPException(502, "Telegram javob bermadi, birozdan keyin qayta urining")
    return {"url": f"https://t.me/{username}?start=f_{db.create_invite(user['id'])}"}


@router.post("/live")
async def live_help(user=Depends(current_user)):
    """Botga jonli joylashuvni ulashish yo'riqnomasini yuboradi."""
    throttle(user["id"], "live", 5)
    if not await bot.send(user["id"], bot.LIVE_HELP):
        raise HTTPException(502, "Bot sizga yoza olmadi. Avval botda /start ni bosing")
    return {"ok": True}


@router.post("/person")
async def person(body: TargetIn, user=Depends(current_user)):
    """Birovning profilini ochish: ko'rishni sanaydi va raqamlarni qaytaradi."""
    target = find_target(user, body.id)
    if not db.can_see(user, target):
        raise HTTPException(404, "Foydalanuvchi topilmadi")
    db.count_view(user["id"], target["id"])
    return db.stats(user, target)


@router.post("/unfriend")
async def unfriend(body: TargetIn, user=Depends(current_user)):
    db.unfriend(user["id"], find_target(user, body.id)["id"])
    return {"me": profile(user)}


def save_photo(user, data: bytes) -> dict:
    image = photos.normalize(data)
    if image is None:
        raise HTTPException(400, "Bu faylni rasm sifatida ochib bo'lmadi")
    db.set_photo(user["id"], image)
    return {"me": profile(user)}


@router.post("/photo")
async def upload_photo(request: Request, user=Depends(current_user)):
    throttle(user["id"], "photo", 2)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > photos.MAX_BYTES:
            raise HTTPException(413, "Rasm juda katta")
    return save_photo(user, bytes(data))


@router.post("/photo/telegram")
async def telegram_photo(user=Depends(current_user)):
    throttle(user["id"], "photo", 2)
    data = await bot.profile_photo(user["id"])
    if data is None:
        raise HTTPException(404, "Telegram rasmingiz topilmadi yoki maxfiylik sozlamasi bilan yopilgan")
    return save_photo(user, data)


@router.delete("/photo")
async def delete_photo(user=Depends(current_user)):
    db.set_photo(user["id"], None)
    return {"me": profile(user)}


@router.get("/photo/{pid}")
async def get_photo(pid: str, user=Depends(current_user)):
    data = db.photo_for(user, pid)
    if data is None:
        raise HTTPException(404, "Rasm topilmadi")
    return Response(data, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/request")
async def request_chat(body: TargetIn, user=Depends(current_user)):
    uid = user["id"]
    throttle(uid, "request", 1)
    target = find_target(user, body.id)
    if not db.can_see(user, target):
        raise HTTPException(403, "Hozir so'rov yuborib bo'lmaydi")
    if db.request_between(uid, target["id"]):
        raise HTTPException(409, "So'rov allaqachon yuborilgan")
    if db.requests_today(uid) >= config.REQUESTS_PER_DAY:
        raise HTTPException(429, "Bugungi so'rovlar tugadi")
    rid = db.create_request(uid, target["id"])
    if not config.DEV_MODE and not await bot.send_request(rid, user, target):
        db.delete_request(rid)
        raise HTTPException(502, "Bu odamga bot orqali xabar yetkazib bo'lmadi")
    return {"request": "pending"}


@router.post("/block")
async def block(body: TargetIn, user=Depends(current_user)):
    db.block(user["id"], find_target(user, body.id)["id"])
    return {"ok": True}


@router.post("/report")
async def report(body: TargetIn, user=Depends(current_user)):
    target = find_target(user, body.id)
    await bot.notify_admin(target, db.report(user["id"], target["id"]))
    return {"ok": True}


@router.delete("/me")
async def delete_me(user=Depends(current_user)):
    db.delete_user(user["id"])
    return {"ok": True}
