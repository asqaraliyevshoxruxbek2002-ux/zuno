"""SQLite bazasi. Aniq koordinata faqat do'stlarga beriladi, odam buni o'chirsa yozilmaydi ham."""
import math
import secrets
import sqlite3
import time
from pathlib import Path

from . import config
from .privacy import M_PER_DEG, blur, distance_m

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,            -- Telegram ID, boshqalarga berilmaydi
    pub TEXT NOT NULL UNIQUE,          -- boshqalarga ko'rinadigan tasodifiy ID
    name TEXT NOT NULL,
    username TEXT,
    adult INTEGER NOT NULL DEFAULT 0,
    visible INTEGER NOT NULL DEFAULT 0,
    suspended INTEGER NOT NULL DEFAULT 0,
    lat REAL, lon REAL, loc_at INTEGER, -- xiralashtirilgan joylashuv
    seen_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS users_geo ON users(visible, lat, lon);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_id INTEGER NOT NULL, to_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL,
    UNIQUE(from_id, to_id)
);
CREATE TABLE IF NOT EXISTS blocks (
    by_id INTEGER NOT NULL, target_id INTEGER NOT NULL, PRIMARY KEY(by_id, target_id)
);
CREATE TABLE IF NOT EXISTS reports (
    by_id INTEGER NOT NULL, target_id INTEGER NOT NULL, created_at INTEGER NOT NULL,
    PRIMARY KEY(by_id, target_id)
);
CREATE TABLE IF NOT EXISTS photos (
    user_id INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS friends (   -- har do'stlik ikki qator: A-B va B-A
    user_id INTEGER NOT NULL, friend_id INTEGER NOT NULL, PRIMARY KEY(user_id, friend_id)
);
CREATE TABLE IF NOT EXISTS friend_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_id INTEGER NOT NULL, to_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', created_at INTEGER NOT NULL,
    UNIQUE(from_id, to_id)
);
CREATE TABLE IF NOT EXISTS invites (
    token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at INTEGER NOT NULL
);
-- Boshqaruv paneli uchun: qachon ko'rinish yoqildi yoki o'chirildi. Kimligi yozilmaydi.
CREATE TABLE IF NOT EXISTS events (at INTEGER NOT NULL, kind TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_at ON events(at);
-- Shu kuni kim kirgan (kunlik faollar soni uchun), 31 kundan keyin o'chadi.
CREATE TABLE IF NOT EXISTS activity (day INTEGER NOT NULL, user_id INTEGER NOT NULL, PRIMARY KEY(day, user_id));
-- Faqat takroriy ko'rishni sanamaslik uchun, bir kundan keyin o'chadi. Jami son users.views da.
CREATE TABLE IF NOT EXISTS recent_views (
    target_id INTEGER NOT NULL, viewer_id INTEGER NOT NULL, at INTEGER NOT NULL,
    PRIMARY KEY(target_id, viewer_id)
);
"""

con: sqlite3.Connection
secret: bytes


TASHKENT_SEC = 5 * 3600


def now() -> int:
    return int(time.time())


def today() -> int:
    return (now() + TASHKENT_SEC) // 86400


def connect(path: str = config.DB_PATH) -> None:
    global con, secret
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA secure_delete=ON")
    con.executescript(SCHEMA)
    have = {c["name"] for c in con.execute("PRAGMA table_info(users)")}
    for column in ("friends_only", "views", "joined_at"):
        if column not in have:
            con.execute(f"ALTER TABLE users ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")
    con.execute("UPDATE users SET joined_at=? WHERE joined_at=0", (now(),))
    # exact: 1 do'stlari aniq joyini ko'radi, 0 o'chirgan, NULL hali bu haqda xabar berilmagan (ilova xabar berib yoqadi).
    for column in ("exact INTEGER", "exact_lat REAL", "exact_lon REAL", "exact_error INTEGER",
                   "live_until INTEGER"):  # jonli joylashuv qachongacha ulashilgan
        if column.split()[0] not in have:
            con.execute(f"ALTER TABLE users ADD COLUMN {column}")
    for column in {"home_lat", "home_lon"} & have:  # uy hududi olib tashlangan
        con.execute(f"ALTER TABLE users DROP COLUMN {column}")
    if "handle" not in have:
        con.execute("ALTER TABLE users ADD COLUMN handle TEXT")  # o'zi tanlagan Zuno ID
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_handle ON users(handle)")
    con.execute("INSERT OR IGNORE INTO meta VALUES('events_since', ?)", (str(now()),))
    con.execute("INSERT OR IGNORE INTO meta VALUES('secret', ?)", (secrets.token_hex(32),))
    secret = bytes.fromhex(con.execute("SELECT value FROM meta WHERE key='secret'").fetchone()[0])


def one(sql: str, *args):
    return con.execute(sql, args).fetchone()


def get_user(uid: int):
    return one("SELECT * FROM users WHERE id=?", uid)


def by_pub(pub: str):
    return one("SELECT * FROM users WHERE pub=?", pub)


def upsert_user(uid: int, name: str, username: str | None):
    con.execute(
        "INSERT INTO users(id, pub, name, username, joined_at) VALUES(?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name, username=excluded.username",
        (uid, secrets.token_urlsafe(9), (name or "Foydalanuvchi")[:64], username, now()),
    )
    return get_user(uid)


def set_handle(uid: int, handle: str) -> bool:
    """False: bu ID band."""
    try:
        con.execute("UPDATE users SET handle=? WHERE id=?", (handle, uid))
        return True
    except sqlite3.IntegrityError:
        return False


def search(viewer: int, prefix: str) -> list[dict]:
    # "{" belgisi ASCII'da "z" dan keyin turadi: shu prefiks bilan boshlangan hamma ID.
    rows = con.execute(
        "SELECT * FROM users WHERE handle>=? AND handle<? AND id<>? AND suspended=0 "
        "AND id NOT IN (SELECT target_id FROM blocks WHERE by_id=?) "
        "AND id NOT IN (SELECT by_id FROM blocks WHERE target_id=?) ORDER BY LENGTH(handle), handle LIMIT 10",
        (prefix, prefix + "{", viewer, viewer, viewer)).fetchall()
    return [{"id": u["pub"], "name": u["name"], "handle": u["handle"], "relation": relation(viewer, u["id"])}
            for u in rows]


def relation(viewer: int, other: int) -> str | None:
    """friend, incoming (u taklif yuborgan), sent (men yuborganman) yoki None."""
    if are_friends(viewer, other):
        return "friend"
    if one("SELECT 1 FROM friend_requests WHERE from_id=? AND to_id=? AND status='pending'", other, viewer):
        return "incoming"
    # Rad etilgani yuboruvchiga aytilmaydi, "sent" bo'lib turadi.
    return "sent" if one("SELECT 1 FROM friend_requests WHERE from_id=? AND to_id=?", viewer, other) else None


def befriend(a: int, b: int) -> None:
    forget_friend_requests(a, b)
    con.executemany("INSERT OR IGNORE INTO friends VALUES(?,?)", [(a, b), (b, a)])


def forget_friend_requests(a: int, b: int) -> None:
    con.execute("DELETE FROM friend_requests WHERE (from_id=? AND to_id=?) OR (from_id=? AND to_id=?)", (a, b, b, a))


def friend_requests_today(uid: int) -> int:
    return one("SELECT COUNT(*) FROM friend_requests WHERE from_id=? AND created_at>?", uid, now() - 86400)[0]


def create_friend_request(a: int, b: int) -> int:
    return con.execute("INSERT INTO friend_requests(from_id, to_id, created_at) VALUES(?,?,?)", (a, b, now())).lastrowid


def delete_friend_request(rid: int) -> None:
    con.execute("DELETE FROM friend_requests WHERE id=?", (rid,))


def answer_friend_request(rid: int, to_id: int, accept: bool):
    """Yuboruvchini qaytaradi. Faqat qabul qiluvchining o'zi va faqat bir marta javob bera oladi."""
    req = one("SELECT * FROM friend_requests WHERE id=? AND to_id=? AND status='pending'", rid, to_id)
    sender = get_user(req["from_id"]) if req else None
    if sender is None or sender["suspended"]:
        return None
    if accept:
        befriend(sender["id"], to_id)
    else:
        con.execute("UPDATE friend_requests SET status='declined' WHERE id=?", (rid,))
    return sender


def touch(uid: int) -> None:
    con.execute("UPDATE users SET seen_at=? WHERE id=?", (now(), uid))
    con.execute("INSERT OR IGNORE INTO activity VALUES(?,?)", (today(), uid))


def set_visible(uid: int, on: bool) -> None:
    user = get_user(uid)
    if user and bool(user["visible"]) != on:
        con.execute("INSERT INTO events VALUES(?,?)", (now(), "on" if on else "off"))
    if on:
        con.execute("UPDATE users SET visible=1, adult=1 WHERE id=?", (uid,))
    else:
        con.execute("UPDATE users SET visible=0, lat=NULL, lon=NULL, loc_at=NULL, exact_lat=NULL, exact_lon=NULL WHERE id=?", (uid,))


def save_location(uid: int, lat: float, lon: float, error: float | None = None) -> str:
    """Natija: 'saved' yoki 'hidden'."""
    user = get_user(uid)
    if not user or not user["visible"] or user["suspended"]:
        return "hidden"
    b_lat, b_lon = blur(secret, uid, lat, lon)
    exact = (lat, lon, None if error is None else round(error)) if user["exact"] else (None, None, None)
    con.execute("UPDATE users SET lat=?, lon=?, loc_at=?, exact_lat=?, exact_lon=?, exact_error=? WHERE id=?",
                (b_lat, b_lon, now(), *exact, uid))
    return "saved"


def set_photo(uid: int, data: bytes | None) -> None:
    if data is None:
        con.execute("DELETE FROM photos WHERE user_id=?", (uid,))
    else:
        con.execute("INSERT OR REPLACE INTO photos VALUES(?,?,?)", (uid, secrets.token_urlsafe(12), data))


def photo_id(uid: int) -> str | None:
    row = one("SELECT id FROM photos WHERE user_id=?", uid)
    return row["id"] if row else None


def photo_for(viewer, pid: str) -> bytes | None:
    """Rasmni faqat egasi va uni xaritada ko'ra oladigan odam oladi."""
    row = one("SELECT p.data, u.* FROM photos p JOIN users u ON u.id=p.user_id WHERE p.id=?", pid)
    if row is None:
        return None
    return row["data"] if row["id"] == viewer["id"] or can_see(viewer, row) else None


def set_friends_only(uid: int, on: bool) -> None:
    con.execute("UPDATE users SET friends_only=? WHERE id=?", (int(on), uid))


def set_exact(uid: int, on: bool) -> None:
    con.execute("UPDATE users SET exact=?, exact_lat=NULL, exact_lon=NULL, exact_error=NULL WHERE id=?", (int(on), uid))


def set_live(uid: int, until: int | None) -> None:
    con.execute("UPDATE users SET live_until=? WHERE id=?", (until, uid))


def are_friends(a: int, b: int) -> bool:
    return one("SELECT 1 FROM friends WHERE user_id=? AND friend_id=?", a, b) is not None


def can_see(viewer, target) -> bool:
    if not (viewer["visible"] and target["visible"]) or viewer["suspended"] or target["suspended"]:
        return False
    if is_blocked(viewer["id"], target["id"]):
        return False
    return are_friends(viewer["id"], target["id"]) or not (viewer["friends_only"] or target["friends_only"])


def friend_list(uid: int) -> list[dict]:
    rows = con.execute(
        "SELECT u.pub, u.name, u.handle FROM friends f JOIN users u ON u.id=f.friend_id WHERE f.user_id=? ORDER BY u.name", (uid,))
    return [{"id": r["pub"], "name": r["name"], "handle": r["handle"]} for r in rows]


def count_view(viewer: int, target: int) -> None:
    row = one("SELECT at FROM recent_views WHERE target_id=? AND viewer_id=?", target, viewer)
    if viewer == target or (row and now() - row["at"] < config.VIEW_REPEAT_SEC):
        return
    con.execute("INSERT OR REPLACE INTO recent_views VALUES(?,?,?)", (target, viewer, now()))
    con.execute("UPDATE users SET views=views+1 WHERE id=?", (target,))


def stats(viewer, target) -> dict:
    """Profil raqamlari. Do'stlarning rasmi faqat viewer ularni o'zi ham ko'ra olsa beriladi."""
    friends = con.execute(
        "SELECT u.*, p.id AS photo FROM friends f JOIN users u ON u.id=f.friend_id "
        "LEFT JOIN photos p ON p.user_id=u.id WHERE f.user_id=?", (target["id"],)).fetchall()
    faces = [f["photo"] for f in friends if f["photo"] and f["id"] != viewer["id"] and can_see(viewer, f)]
    # Do'stlari ro'yxatini profilni ocha olgan hamma ko'radi. Joylashuv bu yerda hech qachon berilmaydi.
    people = sorted(({"id": f["pub"], "name": f["name"], "handle": f["handle"], "relation": relation(viewer["id"], f["id"])}
                     for f in friends if f["id"] != viewer["id"] and f["handle"] and not f["suspended"]
                     and not is_blocked(viewer["id"], f["id"])), key=lambda p: p["name"].lower())
    return {
        "friends": len(friends), "faces": faces[:3], "people": people,
        "views": one("SELECT views FROM users WHERE id=?", target["id"])[0], "joined_at": target["joined_at"],
    }


def unfriend(a: int, b: int) -> None:
    forget_friend_requests(a, b)
    con.execute("DELETE FROM friends WHERE (user_id=? AND friend_id=?) OR (user_id=? AND friend_id=?)", (a, b, b, a))


def invites_today(uid: int) -> int:
    return one("SELECT COUNT(*) FROM invites WHERE user_id=? AND created_at>?", uid, now() - 86400)[0]


def create_invite(uid: int) -> str:
    token = secrets.token_urlsafe(12)
    con.execute("INSERT INTO invites VALUES(?,?,?)", (token, uid, now()))
    return token


def invite_owner(token: str, guest: int):
    """Taklif egasi. Taklif eskirgan, ishlatilgan yoki orada blok bo'lsa None."""
    owner = one(
        "SELECT u.* FROM invites i JOIN users u ON u.id=i.user_id "
        "WHERE i.token=? AND i.created_at>? AND u.suspended=0", token, now() - config.INVITE_TTL_SEC)
    return None if owner is None or is_blocked(owner["id"], guest) else owner


def accept_invite(token: str, guest: int):
    owner = invite_owner(token, guest)
    if owner is None or owner["id"] == guest:
        return None
    con.execute("DELETE FROM invites WHERE token=?", (token,))
    befriend(owner["id"], guest)
    return owner


def is_blocked(a: int, b: int) -> bool:
    return one(
        "SELECT 1 FROM blocks WHERE (by_id=? AND target_id=?) OR (by_id=? AND target_id=?)", a, b, b, a
    ) is not None


def block(by: int, target: int) -> None:
    con.execute("INSERT OR IGNORE INTO blocks VALUES(?,?)", (by, target))
    unfriend(by, target)
    con.execute(
        "DELETE FROM requests WHERE (from_id=? AND to_id=?) OR (from_id=? AND to_id=?)",
        (by, target, target, by),
    )


def report(by: int, target: int) -> int:
    """Shikoyat yozadi, bloklaydi va shikoyatchilar sonini qaytaradi."""
    con.execute("INSERT OR IGNORE INTO reports VALUES(?,?,?)", (by, target, now()))
    block(by, target)
    count = one("SELECT COUNT(*) FROM reports WHERE target_id=?", target)[0]
    if count >= config.REPORTS_TO_SUSPEND:
        set_suspended(target, True)
    return count


def set_suspended(uid: int, on: bool) -> None:
    con.execute("UPDATE users SET suspended=? WHERE id=?", (int(on), uid))
    if on:
        set_visible(uid, False)
    else:
        con.execute("DELETE FROM reports WHERE target_id=?", (uid,))


def request_between(a: int, b: int):
    """Qabul qilingan so'rov ikki tomonga ham amal qiladi."""
    return one(
        "SELECT * FROM requests WHERE (from_id=? AND to_id=?) "
        "OR (from_id=? AND to_id=? AND status='accepted') ORDER BY status='accepted' DESC LIMIT 1",
        a, b, b, a,
    )


def requests_today(uid: int) -> int:
    return one("SELECT COUNT(*) FROM requests WHERE from_id=? AND created_at>?", uid, now() - 86400)[0]


def create_request(a: int, b: int) -> int:
    return con.execute(
        "INSERT INTO requests(from_id, to_id, created_at) VALUES(?,?,?)", (a, b, now())
    ).lastrowid


def delete_request(rid: int) -> None:
    con.execute("DELETE FROM requests WHERE id=?", (rid,))


def answer_request(rid: int, to_id: int, status: str):
    """Faqat qabul qiluvchining o'zi va faqat bir marta javob bera oladi."""
    done = con.execute(
        "UPDATE requests SET status=? WHERE id=? AND to_id=? AND status='pending'", (status, rid, to_id)
    ).rowcount
    return one("SELECT * FROM requests WHERE id=?", rid) if done else None


def nearby(viewer: int, lat: float, lon: float, around: bool) -> list[dict]:
    """Do'stlar, around yoqilgan bo'lsa atrofdagi boshqalar ham."""
    only_friends = not around or get_user(viewer)["friends_only"]
    d_lat = config.SEARCH_RADIUS_M / M_PER_DEG
    d_lon = d_lat / max(math.cos(math.radians(lat)), 0.01)
    rows = con.execute(
        "SELECT u.*, f.friend_id IS NOT NULL AS friend FROM users u "
        "LEFT JOIN friends f ON f.user_id=? AND f.friend_id=u.id "
        "WHERE u.visible=1 AND u.suspended=0 AND u.id<>? AND u.loc_at>? "
        # Do'stlar masofadan qat'i nazar ko'rinadi, boshqalar faqat atrofda bo'lsa.
        "AND (f.friend_id IS NOT NULL OR (?=0 AND u.friends_only=0 "
        "     AND u.lat BETWEEN ? AND ? AND u.lon BETWEEN ? AND ?)) "
        "AND u.id NOT IN (SELECT target_id FROM blocks WHERE by_id=?) "
        "AND u.id NOT IN (SELECT by_id FROM blocks WHERE target_id=?) "
        "ORDER BY friend DESC, u.seen_at DESC LIMIT 200",
        (viewer, viewer, now() - config.LOCATION_TTL_SEC, int(only_friends),
         lat - d_lat, lat + d_lat, lon - d_lon, lon + d_lon, viewer, viewer),
    ).fetchall()
    people = []
    for u in rows:
        friend = bool(u["friend"])
        if not friend and distance_m(lat, lon, u["lat"], u["lon"]) > config.SEARCH_RADIUS_M:
            continue
        # Aniq nuqta faqat do'stga va faqat egasi o'chirmagan bo'lsa.
        exact = friend and u["exact"] == 1 and u["exact_lat"] is not None
        req = request_between(viewer, u["id"])
        accepted = friend or (req is not None and req["status"] == "accepted")
        people.append({
            "id": u["pub"], "name": u["name"], "handle": u["handle"], "friend": friend,
            "relation": relation(viewer, u["id"]), "photo": photo_id(u["id"]),
            "lat": u["exact_lat"] if exact else u["lat"], "lon": u["exact_lon"] if exact else u["lon"],
            "exact": exact, "error_m": u["exact_error"] if exact else None,
            "online": now() - u["seen_at"] <= config.ONLINE_SEC,
            "updated_min": (now() - u["loc_at"]) // 60,
            # Rad etilgani yuboruvchiga aytilmaydi, "kutilmoqda" bo'lib turadi.
            "request": "accepted" if accepted else (None if req is None else "pending"),
            "username": u["username"] if accepted else None,
        })
    return people


def reset_weekly_views() -> None:
    """Ko'rishlar soni har dushanba, Toshkent vaqti bilan 00:00 da noldan boshlanadi."""
    week = str((now() + TASHKENT_SEC + 3 * 86400) // (7 * 86400))  # 1970-01-01 payshanba edi
    saved = one("SELECT value FROM meta WHERE key='views_week'")
    if saved and saved["value"] != week:
        con.execute("UPDATE users SET views=0")
    con.execute("INSERT OR REPLACE INTO meta VALUES('views_week', ?)", (week,))


def purge_old_locations() -> None:
    con.execute("DELETE FROM recent_views WHERE at<=?", (now() - 86400,))
    con.execute("DELETE FROM events WHERE at<=?", (now() - 62 * 86400,))
    con.execute("DELETE FROM activity WHERE day<=?", (today() - 31,))
    con.execute("DELETE FROM invites WHERE created_at<=?", (now() - config.INVITE_TTL_SEC,))
    con.execute(
        "UPDATE users SET lat=NULL, lon=NULL, loc_at=NULL, exact_lat=NULL, exact_lon=NULL WHERE loc_at<=?",
        (now() - config.LOCATION_TTL_SEC,),
    )


def delete_user(uid: int) -> None:
    """Ma'lumotni o'chiradi. Boshqalar qo'ygan blok va to'xtatish belgisi qoladi,
    aks holda o'chirib qayta kirish bilan ulardan qochish mumkin bo'lardi."""
    set_visible(uid, False)
    con.execute("DELETE FROM activity WHERE user_id=?", (uid,))
    con.execute("DELETE FROM requests WHERE from_id=? OR to_id=?", (uid, uid))
    con.execute("DELETE FROM blocks WHERE by_id=?", (uid,))
    con.execute("DELETE FROM friends WHERE user_id=? OR friend_id=?", (uid, uid))
    con.execute("DELETE FROM friend_requests WHERE from_id=? OR to_id=?", (uid, uid))
    con.execute("DELETE FROM invites WHERE user_id=?", (uid,))
    con.execute("DELETE FROM recent_views WHERE target_id=? OR viewer_id=?", (uid, uid))
    set_photo(uid, None)
    con.execute("DELETE FROM users WHERE id=? AND suspended=0", (uid,))
    con.execute(
        "UPDATE users SET name='-', username=NULL, handle=NULL, exact=NULL, live_until=NULL, visible=0, lat=NULL, lon=NULL, loc_at=NULL, exact_lat=NULL, exact_lon=NULL "
        "WHERE id=?", (uid,)
    )
