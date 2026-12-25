import asyncio
import hashlib
import hmac
import io
import json
import random
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import pytest
from aiogram.exceptions import TelegramNetworkError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import api, bot, config, db
from app.privacy import blur, distance_m

TOKEN = "123456:TEST"
LAT, LON = 41.3111, 69.2797


def init_data(uid, name="Ali", username=None, age=0, token=TOKEN):
    user = {"id": uid, "first_name": name}
    if username:
        user["username"] = username
    d = {"auth_date": str(int(time.time()) - age), "user": json.dumps(user)}
    check = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(config, "BOT_TOKEN", TOKEN)
    monkeypatch.setattr(config, "DEV_MODE", False)
    monkeypatch.setattr(api, "throttle", lambda *a: None)
    monkeypatch.setattr(bot, "bot", None)  # testlar haqiqiy Telegramga chiqmaydi
    monkeypatch.setattr(bot, "send", AsyncMock(return_value=True))
    db.connect(":memory:")
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def post(client, uid, path, body, **kw):
    return client.post(f"/api/{path}", json=body, headers={"X-Init-Data": init_data(uid, **kw)})


def join(client, uid, lat=LAT, lon=LON, around=True, **kw):
    if not (db.get_user(uid) and db.get_user(uid)["handle"]):
        assert post(client, uid, "handle", {"handle": f"user_{uid}"}, **kw).status_code == 200
    assert post(client, uid, "visible", {"on": True, "adult": True}, **kw).status_code == 200
    r = post(client, uid, "sync", {"point": {"lat": lat, "lon": lon}, "around": around}, **kw)
    assert r.status_code == 200
    return r.json()


def test_blur_always_contains_person():
    rnd = random.Random(1)
    for uid in range(3000):
        lat, lon = rnd.uniform(-70, 70), rnd.uniform(-179, 179)
        assert distance_m(lat, lon, *blur(b"s", uid, lat, lon)) <= config.BLUR_RADIUS_M


def test_blur_is_stable_and_differs_between_users():
    assert blur(b"s", 1, LAT, LON) == blur(b"s", 1, LAT, LON)
    assert len({blur(b"s", u, LAT, LON) for u in range(50)}) == 50


def test_exact_location_never_stored_or_returned(client):
    # Doira markazi 6 xonagacha yaxlitlanadi, shuning uchun 8 xonali son tasodifan mos kelmaydi.
    lat, lon = 41.31112345, 69.27971234
    join(client, 1, lat, lon, username="ali_secret")
    r = join(client, 2, lat, lon)
    assert len(r["people"]) == 1
    text = json.dumps(r)
    for out in (text, "\n".join(db.con.iterdump())):
        assert str(lat) not in out and str(lon) not in out
    assert "ali_secret" not in text and "distance" not in text
    for u in (db.get_user(1), db.get_user(2)):
        assert (u["lat"], u["lon"]) != (round(lat, 6), round(lon, 6))


def test_exact_location_only_for_friends_with_consent(client):
    lat, lon = 41.31112345, 69.27971234
    for uid in (1, 2, 3):
        join(client, uid, lat, lon)
    db.befriend(1, 2)
    pub = db.get_user(1)["pub"]

    def seen(uid, who=pub):
        return next(p for p in join(client, uid, lat, lon)["people"] if p["id"] == who)

    assert db.get_user(1)["exact"] is None and not seen(2)["exact"]  # so'ralmaguncha taxminiy
    assert post(client, 1, "exact", {"on": True}).json()["me"]["exact"] is True
    post(client, 1, "sync", {"point": {"lat": lat, "lon": lon, "accuracy": 12.4}})
    p = seen(2)
    assert (p["lat"], p["lon"], p["exact"], p["error_m"]) == (lat, lon, True, 12)
    stranger = seen(3)
    assert not stranger["exact"] and stranger["error_m"] is None and str(lat) not in json.dumps(stranger)
    assert (stranger["lat"], stranger["lon"]) == (db.get_user(1)["lat"], db.get_user(1)["lon"])
    assert not seen(1, db.get_user(2)["pub"])["exact"]  # do'sti rozi bo'lmagan

    db.unfriend(1, 2)
    assert not seen(2)["exact"]
    db.befriend(1, 2)
    post(client, 1, "exact", {"on": False})
    assert not seen(2)["exact"] and db.get_user(1)["exact_lat"] is None
    assert str(lat) not in "\n".join(db.con.iterdump())


def test_exact_location_is_erased(client):
    def fresh():
        join(client, 1)
        post(client, 1, "exact", {"on": True})
        join(client, 1)
        assert db.get_user(1)["exact_lat"] == LAT

    fresh()
    post(client, 1, "visible", {"on": False})
    assert db.get_user(1)["exact_lat"] is None
    fresh()
    db.con.execute("UPDATE users SET loc_at=1")
    db.purge_old_locations()
    assert db.get_user(1)["exact_lat"] is None


def test_auth(client):
    assert client.post("/api/sync", json={}).status_code == 401
    for bad in (init_data(1, token="9:X"), init_data(1, age=90000)):
        assert client.post("/api/sync", json={}, headers={"X-Init-Data": bad}).status_code == 401


def test_hidden_by_default_and_reciprocal(client):
    join(client, 1)
    r = post(client, 2, "sync", {"point": {"lat": LAT, "lon": LON}}).json()
    assert r["people"] == [] and r["me"]["visible"] is False
    assert join(client, 1)["people"] == []
    assert post(client, 3, "visible", {"on": True}).status_code == 400


def test_hide_far_and_expired(client):
    join(client, 1)
    assert join(client, 3, lat=42.5)["people"] == []
    db.con.execute("UPDATE users SET loc_at=1 WHERE id=1")
    assert join(client, 2)["people"] == []
    db.purge_old_locations()
    assert db.get_user(1)["lat"] is None
    join(client, 1)
    post(client, 1, "visible", {"on": False})
    assert db.get_user(1)["lat"] is None


def press(uid, data, username=None):
    c = SimpleNamespace(
        data=data, from_user=SimpleNamespace(id=uid, first_name="X", username=username),
        message=SimpleNamespace(edit_text=AsyncMock(), edit_reply_markup=AsyncMock()), answer=AsyncMock())
    asyncio.run(bot.on_request(c))


def test_request_flow(client):
    join(client, 1, username="ali")
    pub = join(client, 2)["people"][0]["id"]
    assert post(client, 2, "request", {"id": pub}).status_code == 200
    assert post(client, 2, "request", {"id": pub}).status_code == 409
    rid = db.one("SELECT id FROM requests")[0]
    press(2, f"rq:accept:{rid}")  # yuboruvchi o'zi qabul qila olmaydi
    assert join(client, 2)["people"][0]["username"] is None
    press(1, f"rq:accept:{rid}", "ali")
    assert join(client, 2)["people"][0]["username"] == "ali"


def test_decline_is_not_revealed(client):
    join(client, 1, username="ali")
    pub = join(client, 2)["people"][0]["id"]
    post(client, 2, "request", {"id": pub})
    press(1, f"rq:decline:{db.one('SELECT id FROM requests')[0]}", "ali")
    p = join(client, 2)["people"][0]
    assert p["request"] == "pending" and p["username"] is None


def test_undelivered_request_is_removed(client, monkeypatch):
    join(client, 1)
    pub = join(client, 2)["people"][0]["id"]
    monkeypatch.setattr(bot, "send", AsyncMock(return_value=False))
    assert post(client, 2, "request", {"id": pub}).status_code == 502
    assert db.one("SELECT COUNT(*) FROM requests")[0] == 0


def test_block_hides_both_and_survives_rejoin(client):
    join(client, 1)
    pub = join(client, 2)["people"][0]["id"]
    post(client, 2, "block", {"id": pub})
    client.delete("/api/me", headers={"X-Init-Data": init_data(1)})
    assert join(client, 1)["people"] == [] and join(client, 2)["people"] == []


def test_reports_suspend_and_survive_delete(client):
    join(client, 1)
    pub = db.get_user(1)["pub"]
    for uid in (2, 3, 4):
        join(client, uid)
        assert post(client, uid, "report", {"id": pub}).status_code == 200
    assert db.get_user(1)["suspended"] == 1
    client.delete("/api/me", headers={"X-Init-Data": init_data(1)})
    assert post(client, 1, "visible", {"on": True, "adult": True}).status_code == 403


def test_live_location_update(client):
    join(client, 1)
    before = db.get_user(1)["lat"]
    m = SimpleNamespace(location=SimpleNamespace(live_period=900, latitude=LAT + 0.05, longitude=LON, horizontal_accuracy=3000),
                        date=datetime.now(timezone.utc), forward_origin=None, from_user=SimpleNamespace(id=1))
    asyncio.run(bot.live_update(m))
    assert db.get_user(1)["lat"] == before  # noaniq joy olinmaydi
    m.location.horizontal_accuracy = None
    asyncio.run(bot.live_update(m))
    assert db.get_user(1)["lat"] > before
    assert db.get_user(1)["seen_at"] > 0


def test_live_state(client):
    join(client, 1)
    post(client, 1, "exact", {"on": True})

    def state():
        return post(client, 1, "sync", {}).json()["me"]

    def update(period, age=0):
        m = SimpleNamespace(location=SimpleNamespace(live_period=period, latitude=LAT, longitude=LON, horizontal_accuracy=10),
                            date=datetime.fromtimestamp(time.time() - age, timezone.utc), forward_origin=None,
                            from_user=SimpleNamespace(id=1))
        asyncio.run(bot.live_update(m))

    assert state()["live"] is False
    update(0x7FFFFFFF)  # o'zim to'xtatgunimcha
    assert state()["live"] is True and state()["spot"] == {"lat": LAT, "lon": LON}
    assert "spot" not in json.dumps(join(client, 2)["people"])
    update(None)
    assert state()["live"] is False
    update(900, age=1000)  # muddati o'tgan
    assert state()["live"] is False


def jpeg(size=(600, 400), gps=False):
    exif = Image.Exif()
    if gps:
        exif[0x010E] = "SECRET-PLACE"
        exif.get_ifd(0x8825)[1] = "N"
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, "JPEG", exif=exif)
    return out.getvalue()


def upload(client, uid, data):
    return client.post("/api/photo", content=data, headers={"X-Init-Data": init_data(uid)})


def fetch(client, uid, pid):
    return client.get(f"/api/photo/{pid}", headers={"X-Init-Data": init_data(uid)})


def test_photo_is_cleaned_shared_and_deleted(client):
    join(client, 1)
    original = jpeg(gps=True)
    assert b"SECRET-PLACE" in original
    pid = upload(client, 1, original).json()["me"]["photo"]
    seen = join(client, 2)["people"][0]
    assert seen["photo"] == pid
    r = fetch(client, 2, pid)
    assert r.status_code == 200 and b"SECRET-PLACE" not in r.content
    img = Image.open(io.BytesIO(r.content))
    assert img.size == (320, 320) and not img.getexif()
    client.delete("/api/photo", headers={"X-Init-Data": init_data(1)})
    assert fetch(client, 2, pid).status_code == 404
    assert join(client, 2)["people"][0]["photo"] is None


def test_photo_access(client):
    join(client, 1)
    pid = upload(client, 1, jpeg()).json()["me"]["photo"]
    assert client.get(f"/api/photo/{pid}").status_code == 401
    assert fetch(client, 2, pid).status_code == 404  # o'zi ko'rinmaydigan odam
    pub = join(client, 2)["people"][0]["id"]
    assert fetch(client, 2, pid).status_code == 200
    post(client, 2, "block", {"id": pub})
    assert fetch(client, 2, pid).status_code == 404
    post(client, 1, "visible", {"on": False})
    join(client, 3)
    assert fetch(client, 3, pid).status_code == 404 and fetch(client, 1, pid).status_code == 200
    client.delete("/api/me", headers={"X-Init-Data": init_data(1)})
    assert db.one("SELECT COUNT(*) FROM photos")[0] == 0


def test_bad_photos_rejected(client):
    for bad in (b"", b"<script>", jpeg()[:200], jpeg((5000, 10))):
        assert upload(client, 1, bad).status_code == 400
    assert upload(client, 1, b"x" * 2_000_001).status_code == 413


def test_telegram_photo(client, monkeypatch):
    monkeypatch.setattr(bot, "profile_photo", AsyncMock(return_value=None))
    assert post(client, 1, "photo/telegram", {}).status_code == 404
    monkeypatch.setattr(bot, "profile_photo", AsyncMock(return_value=jpeg()))
    assert post(client, 1, "photo/telegram", {}).json()["me"]["photo"]


def test_old_database_is_upgraded(tmp_path):
    path = str(tmp_path / "old.db")
    db.connect(path)
    db.upsert_user(1, "Ali", None)
    db.con.execute("ALTER TABLE users DROP COLUMN friends_only")
    db.con.execute("ALTER TABLE users ADD COLUMN home_lat REAL")
    db.con.execute("UPDATE users SET home_lat=41.3, visible=1")
    db.con.close()
    db.connect(path)
    assert "home_lat" not in db.get_user(1).keys() and db.save_location(1, LAT, LON) == "saved"
    assert db.get_user(1)["name"] == "Ali" and db.get_user(1)["friends_only"] == 0
    db.con.close()


def befriend(client, owner, guest):
    url = post(client, owner, "invite", {}).json()["url"]
    token = url.split("start=f_")[1]
    assert db.accept_invite(token, guest)["id"] == owner
    return token


def test_invite_when_telegram_is_down(client, monkeypatch):
    down = SimpleNamespace(me=AsyncMock(side_effect=TelegramNetworkError(method=None, message="x")))
    monkeypatch.setattr(bot, "bot", down)
    assert post(client, 1, "invite", {}).status_code == 502
    assert db.one("SELECT COUNT(*) FROM invites")[0] == 0


def test_invite_is_single_use_and_expires(client):
    for uid in (1, 2, 3):
        join(client, uid)
    token = befriend(client, 1, 2)
    assert db.accept_invite(token, 3) is None
    token = db.create_invite(1)
    assert db.accept_invite(token, 1) is None  # o'zini o'zi taklif qila olmaydi
    db.con.execute("UPDATE invites SET created_at=1")
    assert db.accept_invite(token, 3) is None
    db.block(3, 1)
    assert db.accept_invite(db.create_invite(1), 3) is None


def test_friends_see_each_other_far_away_and_can_write(client):
    join(client, 1, lat=42.5, username="ali")
    assert join(client, 2)["people"] == []
    befriend(client, 1, 2)
    join(client, 1, lat=42.5, username="ali")
    p = join(client, 2)["people"][0]
    assert p["friend"] and p["username"] == "ali" and p["lat"] != 42.5
    post(client, 1, "visible", {"on": False}, username="ali")
    assert join(client, 2)["people"] == []  # do'st ham yashiringan odamni ko'rmaydi


def test_friends_only_mode(client):
    join(client, 1)
    pid = upload(client, 1, jpeg()).json()["me"]["photo"]
    pub = join(client, 3)["people"][0]["id"]
    befriend(client, 1, 2)
    assert post(client, 1, "audience", {"friends_only": True}).json()["me"]["friends_only"] is True
    assert join(client, 3)["people"] == []
    assert fetch(client, 3, pid).status_code == 404
    assert post(client, 3, "request", {"id": pub}).status_code == 403
    assert [p["id"] for p in join(client, 2)["people"] if p["friend"]] == [pub]
    assert fetch(client, 2, pid).status_code == 200
    assert len(join(client, 1)["people"]) == 1  # u ham faqat do'stini ko'radi


def test_unfriend_and_block_end_friendship(client):
    join(client, 1, username="ali")
    join(client, 2)
    befriend(client, 1, 2)
    pub = db.get_user(1)["pub"]
    assert post(client, 2, "unfriend", {"id": pub}).json()["me"]["friends"] == []
    p = join(client, 2)["people"][0]
    assert not p["friend"] and p["username"] is None
    befriend(client, 1, 2)
    post(client, 2, "block", {"id": pub})
    assert not db.are_friends(1, 2) and not db.are_friends(2, 1)


def test_bot_invite_messages(client):
    join(client, 1)
    token = db.create_invite(1)
    m = SimpleNamespace(from_user=SimpleNamespace(id=2, first_name="Vali", username=None), answer=AsyncMock())
    asyncio.run(bot.open_invite(m, SimpleNamespace(args="f_" + token)))
    assert m.answer.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data == f"fr:{token}"
    assert not db.are_friends(1, 2)  # tugma bosilmaguncha do'st emas
    c = SimpleNamespace(data=f"fr:{token}", from_user=m.from_user,
                        message=SimpleNamespace(edit_text=AsyncMock()), answer=AsyncMock())
    asyncio.run(bot.on_invite(c))
    assert db.are_friends(1, 2) and bot.send.call_args.args[0] == 1


def test_profile_views_and_date(client, monkeypatch):
    join(client, 1)
    pub = join(client, 2)["people"][0]["id"]
    r = post(client, 2, "person", {"id": pub}).json()
    assert r["views"] == 1 and r["friends"] == 0 and abs(r["joined_at"] - time.time()) < 5
    assert post(client, 2, "person", {"id": pub}).json()["views"] == 1  # darhol takrori sanalmaydi
    db.con.execute("UPDATE recent_views SET at=at-601")
    assert post(client, 2, "person", {"id": pub}).json()["views"] == 2
    join(client, 3)
    assert post(client, 3, "person", {"id": pub}).json()["views"] == 3
    assert post(client, 1, "person", {"id": pub}).status_code == 404  # o'zini ko'rish sanalmaydi
    assert join(client, 1)["me"]["views"] == 3


def test_friends_of_friend_list(client):
    for uid in range(1, 7):
        join(client, uid)
    for other in (2, 3, 4, 5):
        db.befriend(1, other)
    pub = db.get_user(1)["pub"]
    post(client, 4, "block", {"id": db.get_user(2)["pub"]})
    db.set_suspended(5, True)
    seen = post(client, 2, "person", {"id": pub}).json()["people"]
    assert [p["handle"] for p in seen] == ["user_3"]  # o'zi, bloklagan va to'xtatilgan chiqmaydi
    assert set(seen[0]) == {"id", "name", "handle", "relation"} and seen[0]["relation"] is None
    assert post(client, 2, "friend", {"id": seen[0]["id"]}).json()["relation"] == "sent"
    assert post(client, 2, "person", {"id": pub}).json()["people"][0]["relation"] == "sent"
    seen = post(client, 6, "person", {"id": pub}).json()["people"]  # begona ham ko'radi
    assert [p["handle"] for p in seen] == ["user_2", "user_3", "user_4"]
    assert all(set(p) == {"id", "name", "handle", "relation"} for p in seen)


def test_views_reset_every_monday(client, monkeypatch):
    def at(text):
        t = int(datetime.fromisoformat(text + "+05:00").timestamp())
        monkeypatch.setattr(db, "now", lambda: t)
        db.reset_weekly_views()
        return db.get_user(1)["views"]

    join(client, 1)
    db.con.execute("UPDATE users SET views=7")
    assert at("2026-12-24T12:00:00") == 7  # birinchi ishga tushishda o'chmaydi
    assert at("2026-12-27T23:59:00") == 7
    assert at("2026-12-28T00:00:00") == 0
    db.con.execute("UPDATE users SET views=3")
    assert at("2027-01-03T23:59:00") == 3
    assert at("2027-01-04T00:01:00") == 0


def test_profile_respects_visibility(client):
    join(client, 1)
    pub = join(client, 2)["people"][0]["id"]
    join(client, 3)
    pid = upload(client, 3, jpeg()).json()["me"]["photo"]
    befriend(client, 1, 3)
    r = post(client, 2, "person", {"id": pub}).json()
    assert r["friends"] == 1 and r["faces"] == [pid]
    post(client, 3, "audience", {"friends_only": True})
    r = post(client, 2, "person", {"id": pub}).json()
    assert r["friends"] == 1 and r["faces"] == []  # yashiringan do'stning rasmi berilmaydi
    post(client, 1, "audience", {"friends_only": True})
    views = db.get_user(1)["views"]
    assert post(client, 2, "person", {"id": pub}).status_code == 404
    assert db.get_user(1)["views"] == views


def test_strangers_only_with_around_button(client):
    join(client, 1)
    join(client, 3)
    befriend(client, 1, 2)
    assert [p["friend"] for p in join(client, 2, around=False)["people"]] == [True]
    assert sorted(p["friend"] for p in join(client, 2, around=True)["people"]) == [False, True]


def test_around_range_is_4_km(client):
    km = 1 / 111.32
    join(client, 1, lat=LAT + 3.4 * km)
    join(client, 2, lat=LAT + 4.6 * km)
    seen = [p["id"] for p in join(client, 3)["people"]]
    assert seen == [db.get_user(1)["pub"]]


def test_live_help(client):
    assert post(client, 1, "live", {}).status_code == 200
    bot.send.return_value = False
    assert post(client, 1, "live", {}).status_code == 502


def test_handle_is_required_valid_and_unique(client):
    assert post(client, 1, "visible", {"on": True, "adult": True}).status_code == 400
    for bad in ("abc", "1abcd", "ali vali", "алишер", "a" * 21, "ali-1", ""):
        assert post(client, 1, "handle", {"handle": bad}).status_code == 400
    assert post(client, 1, "handle", {"handle": "admin"}).status_code == 409
    assert post(client, 1, "handle", {"handle": " @Lola_07 "}).json()["me"]["handle"] == "lola_07"
    assert post(client, 2, "handle", {"handle": "LOLA_07"}).status_code == 409
    assert post(client, 1, "handle", {"handle": "lola_07"}).status_code == 200
    db.con.execute("UPDATE users SET visible=1 WHERE id=2")  # ID tanlamagan eski foydalanuvchi
    join(client, 3)
    assert post(client, 2, "sync", {"point": {"lat": LAT, "lon": LON}, "around": True}).json()["people"] == []


def find(client, uid, text):
    return post(client, uid, "search", {"text": text}).json()["people"]


def test_search_by_handle(client):
    join(client, 1, username="ali_telegram")
    join(client, 2)
    r = find(client, 2, "@USER_1")
    assert [p["handle"] for p in r] == ["user_1"] and set(r[0]) == {"id", "name", "handle", "relation"}
    assert find(client, 2, "us") == [] and find(client, 2, "ali_telegram") == [] and find(client, 2, "us%r") == []
    assert find(client, 1, "user_1") == []  # o'zi chiqmaydi
    post(client, 1, "block", {"id": db.get_user(2)["pub"]})
    assert find(client, 2, "user_1") == []


def answer_friend(uid, action):
    rid = db.one("SELECT id FROM friend_requests WHERE status='pending'")[0]
    c = SimpleNamespace(data=f"fq:{action}:{rid}", from_user=SimpleNamespace(id=uid, first_name="X", username=None),
                        message=SimpleNamespace(edit_text=AsyncMock(), edit_reply_markup=AsyncMock()), answer=AsyncMock())
    asyncio.run(bot.on_friend_request(c))


def test_friend_request_flow(client):
    join(client, 1)
    join(client, 2)
    pub = find(client, 2, "user_1")[0]["id"]
    assert post(client, 2, "friend", {"id": pub}).json()["relation"] == "sent"
    assert bot.send.call_args.args[0] == 1
    answer_friend(2, "accept")  # yuboruvchi o'zi qabul qila olmaydi
    assert not db.are_friends(1, 2)
    answer_friend(1, "accept")
    assert db.are_friends(1, 2) and find(client, 2, "user_1")[0]["relation"] == "friend"
    post(client, 1, "unfriend", {"id": db.get_user(2)["pub"]})
    assert find(client, 2, "user_1")[0]["relation"] is None


def test_friend_request_decline_and_mutual(client, monkeypatch):
    for uid in (1, 2, 3):
        join(client, uid)
    one, two = db.get_user(1)["pub"], db.get_user(2)["pub"]
    post(client, 2, "friend", {"id": one})
    answer_friend(1, "decline")
    assert find(client, 2, "user_1")[0]["relation"] == "sent" and not db.are_friends(1, 2)
    bot.send.reset_mock()
    post(client, 2, "friend", {"id": one})
    assert not bot.send.called  # rad etgan odam qayta bezovta qilinmaydi
    post(client, 3, "friend", {"id": two})
    assert post(client, 2, "friend", {"id": db.get_user(3)["pub"]}).json()["relation"] == "friend"
    bot.send.return_value = False
    assert post(client, 3, "friend", {"id": one}).status_code == 502
    assert db.relation(3, 1) is None
