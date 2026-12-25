import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import admin, config, db

BASE = f"http://127.0.0.1:{config.ADMIN_PORT}"
OWN = {"X-Zuno-Admin": "1"}


@pytest.fixture
def client(monkeypatch):
    t = int(datetime.fromisoformat("2026-12-24T18:30:00+05:00").timestamp())
    clock = {"now": t}
    monkeypatch.setattr(db, "now", lambda: clock["now"])
    db.connect(":memory:")
    c = TestClient(admin.app, base_url=BASE)  # lifespan ishlamaydi: haqiqiy bazaga tegmaydi
    c.clock = clock
    return c


def person(uid, name="Ali", handle=None):
    db.upsert_user(uid, name, "maxfiy_username")
    db.set_handle(uid, handle or f"user_{uid}")


def test_only_local_host(client):
    assert client.get("/api/overview").status_code == 200
    for host in ("evil.example", "x.trycloudflare.com", "127.0.0.1:8000"):
        assert client.get("/api/users", headers={"Host": host}).status_code == 403


def test_visibility_events_and_previous_period(client):
    now = client.clock["now"]
    person(1)
    db.set_visible(1, True)
    db.set_visible(1, True)  # o'zgarmagan holat sanalmaydi
    client.clock["now"] = now + 3600
    db.set_visible(1, False)
    v = client.get("/api/overview").json()["visibility"]
    assert (v["on"][-2:], v["off"][-2:]) == ([1, 0], [0, 1]) and sum(v["on"]) == 1
    assert v["previous"] is None  # kecha hali yozilmagan
    client.clock["now"] = now + 26 * 3600
    db.con.execute("UPDATE meta SET value=? WHERE key='events_since'", (now - 90000,))
    v = client.get("/api/overview").json()["visibility"]
    assert v["previous"] == {"on": 1, "off": 1} and sum(v["on"]) == 0
    v = client.get("/api/overview?period=10d").json()["visibility"]
    assert len(v["on"]) == 10 and v["on"][-2] == 1  # kun Toshkent vaqti bilan bo'linadi
    assert client.get("/api/overview?period=1y").status_code == 400


def test_overview_numbers(client):
    for uid in (1, 2, 3):
        person(uid)
    db.set_visible(1, True)
    db.touch(1)
    db.touch(1)
    db.befriend(1, 2)
    d = client.get("/api/overview").json()
    assert (d["users"], d["users_week"], d["visible"], d["online"], d["active_today"], d["friendships"]) == (3, 3, 1, 1, 1, 1)
    assert d["joined"]["values"][-1] == 3 and len(d["joined"]["values"]) == 30


def test_users_search_and_no_location(client):
    person(1, "Ali", "ali_1")
    person(2, "Vali", "vali")
    db.set_visible(1, True)
    db.set_exact(1, True)
    db.save_location(1, 41.31112345, 69.27971234)
    r = client.get("/api/users?q=@ALI_1").json()
    assert [u["handle"] for u in r["users"]] == ["ali_1"] and r["total"] == 1
    text = json.dumps(client.get("/api/users").json())
    assert (r["users"][0]["username"], r["users"][0]["tg_id"]) == ("maxfiy_username", 1)
    assert client.get("/api/users?q=@maxfiy_").json()["total"] == 2
    assert [u["tg_id"] for u in client.get("/api/users?q=2").json()["users"]] == [2]
    assert "41.3" not in text and '"lat"' not in text
    assert client.get("/api/users?q=%25").json()["total"] == 0


def test_reports_and_suspend(client):
    for uid in (1, 2):
        person(uid)
    db.set_visible(1, True)
    db.report(2, 1)
    pub = db.get_user(1)["pub"]
    r = client.get("/api/reports").json()
    assert [(u["id"], u["reports"]) for u in r["users"]] == [(pub, 1)]
    assert client.post("/api/suspend", json={"id": pub, "on": True}).status_code == 403  # begona sayt
    assert client.post("/api/suspend", json={"id": pub, "on": True}, headers=OWN).status_code == 200
    assert db.get_user(1)["suspended"] == 1 and db.get_user(1)["visible"] == 0
    client.post("/api/suspend", json={"id": pub, "on": False}, headers=OWN)
    assert db.get_user(1)["suspended"] == 0 and client.get("/api/reports").json()["users"] == []
    assert client.post("/api/suspend", json={"id": "yoq", "on": True}, headers=OWN).status_code == 404


def test_activity_is_erased(client):
    person(1)
    db.set_visible(1, True)
    db.touch(1)
    db.delete_user(1)
    assert db.one("SELECT COUNT(*) FROM activity")[0] == 0
    assert db.one("SELECT COUNT(*) FROM events WHERE kind='off'")[0] == 1
    client.clock["now"] += 70 * 86400
    db.purge_old_locations()
    assert db.one("SELECT COUNT(*) FROM events")[0] == 0
