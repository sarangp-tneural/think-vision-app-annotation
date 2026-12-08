"""File URLs use a short-lived media token (?mt=), never the login token (?auth=)."""
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import jwt as pyjwt  # noqa: E402
import pytest  # noqa: E402
import _inprocess  # noqa: E402
from _inprocess import fresh_db, get_client  # noqa: E402

server = _inprocess.server
NOW = datetime.now(timezone.utc).isoformat()


@pytest.fixture(scope="module")
def db():
    yield fresh_db()


@pytest.fixture(scope="module")
def client(db):
    return get_client()


@pytest.fixture(scope="module")
def world(client, tmp_path_factory):
    root = tmp_path_factory.mktemp("store")
    old = server.STORAGE_DIR
    server.STORAGE_DIR = str(root)
    r = client.post("/api/auth/register", json={"email": "media@example.com", "password": "pw123456", "name": "media"})
    assert r.status_code == 200, r.text
    uid, login = r.json()["user"]["id"], r.json()["token"]
    h = {"Authorization": f"Bearer {login}"}
    team = next(t for t in client.get("/api/teams", headers=h).json() if t["is_personal"])
    pid = client.post("/api/projects", json={"name": "Media", "team_id": team["id"]}, headers=h).json()["id"]
    path = server.put_object(f"{server.APP_NAME}/projects/{pid}/m1.jpg", b"img", "image/jpeg")["path"]
    yield {"h": h, "uid": uid, "login": login, "pid": pid, "path": path}
    server.STORAGE_DIR = old


def _add_image(db, world):
    db.images.update_one({"id": "m1"}, {"$set": {"id": "m1", "project_id": world["pid"], "storage_path": world["path"],
                                                  "content_type": "image/jpeg", "review_status": "unassigned",
                                                  "annotations": [], "created_at": NOW}}, upsert=True)


def _media(client, world):
    r = client.get("/api/auth/media-token", headers=world["h"])
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_media_token_opens_files_but_not_other_endpoints(client, db, world):
    _add_image(db, world)
    mt = _media(client, world)
    assert client.get(f"/api/files/{world['path']}?mt={mt}").status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {mt}"}).status_code == 401
    assert client.get(f"/api/projects?mt={mt}").status_code == 401


def test_login_token_in_query_is_rejected(client, db, world):
    _add_image(db, world)
    assert client.get(f"/api/files/{world['path']}?auth={world['login']}").status_code == 401
    assert client.get(f"/api/projects?auth={world['login']}").status_code == 401
    assert client.get(f"/api/files/{world['path']}", headers=world["h"]).status_code == 200  # header still works


def test_legacy_query_flag_reopens_only_file_endpoints(client, db, world, monkeypatch):
    _add_image(db, world)
    monkeypatch.setattr(server, "ALLOW_LEGACY_AUTH_QUERY", True)
    assert client.get(f"/api/files/{world['path']}?auth={world['login']}").status_code == 200
    assert client.get(f"/api/projects?auth={world['login']}").status_code == 401


def test_expired_tampered_and_wrong_audience_media_tokens(client, db, world):
    _add_image(db, world)
    expired = pyjwt.encode({"sub": world["uid"], "iat": int(time.time()) - 7200, "exp": datetime.now(timezone.utc) - timedelta(hours=1),
                            "aud": "media"}, server.JWT_SECRET, algorithm="HS256")
    forged = pyjwt.encode({"sub": world["uid"], "iat": int(time.time()), "exp": datetime.now(timezone.utc) + timedelta(hours=1),
                           "aud": "media"}, "not-the-secret", algorithm="HS256")
    for tok in (expired, forged, world["login"]):  # a plain login token is not a media token either
        assert client.get(f"/api/files/{world['path']}?mt={tok}").status_code == 401


def test_password_change_invalidates_media_token(client, db, world):
    _add_image(db, world)
    mt = _media(client, world)
    db.users.update_one({"id": world["uid"]}, {"$set": {"password_changed_at": int(time.time()) + 100}})
    try:
        assert client.get(f"/api/files/{world['path']}?mt={mt}").status_code == 401
    finally:
        db.users.update_one({"id": world["uid"]}, {"$unset": {"password_changed_at": ""}})
