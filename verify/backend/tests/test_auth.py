"""Signing in as a ThinkVision user: ThinkVision's tokens are trusted, nothing else is."""
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import thinkvision
from app.db import SessionLocal
from app.models import User
from tests.conftest import make_user, tv_token


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def tv_me(monkeypatch):
    """Stands in for ThinkVision's GET /api/auth/me: the token's own `sub` and a fixed email per sub."""
    calls = []

    def fake(token):
        import jwt
        sub = jwt.decode(token, options={"verify_signature": False})["sub"]
        calls.append(sub)
        return {"id": sub, "email": f"{sub}@tneuralai.com", "name": "N"}
    monkeypatch.setattr(thinkvision, "fetch_user", fake)
    return calls


def test_me_for_a_linked_user(client):
    _, h = make_user("a@x.com")
    assert client.get("/api/verify/auth/me", headers=h).json()["email"] == "a@x.com"


def test_no_token_wrong_secret_and_expired_are_401(client):
    import jwt
    assert client.get("/api/verify/auth/me").status_code == 401
    bad = jwt.encode({"sub": "x"}, "another-secret-another-secret-123456", algorithm="HS256")
    assert client.get("/api/verify/auth/me", headers=bearer(bad)).status_code == 401
    make_user("a@x.com")
    assert client.get("/api/verify/auth/me", headers=bearer(tv_token("tv-a@x.com", hours=-1))).status_code == 401


def test_missing_secret_refuses_everything(client, monkeypatch):
    _, h = make_user("a@x.com")
    monkeypatch.setattr("app.config.settings.thinkvision_jwt_secret", "")
    assert client.get("/api/verify/auth/me", headers=h).status_code == 401


def test_first_visit_creates_the_user_once(client, tv_me):
    h = bearer(tv_token("u-1"))
    r = client.get("/api/verify/auth/me", headers=h)
    assert r.status_code == 200 and r.json()["email"] == "u-1@tneuralai.com"
    client.get("/api/verify/auth/me", headers=h)
    assert tv_me == ["u-1"]  # ThinkVision was asked only the first time
    with SessionLocal() as db:
        assert len(db.scalars(select(User).where(User.external_id == "u-1")).all()) == 1


def test_a_login_token_for_another_person_cannot_borrow_an_id(client, monkeypatch):
    """ThinkVision answers with a different id than the token's sub: refuse."""
    monkeypatch.setattr(thinkvision, "fetch_user", lambda t: {"id": "someone-else", "email": "z@x.com"})
    assert client.get("/api/verify/auth/me", headers=bearer(tv_token("u-2"))).status_code == 401


def test_thinkvision_unreachable_is_503_not_a_new_user(client, monkeypatch):
    def down(t):
        raise HTTPException(503, "down")
    monkeypatch.setattr(thinkvision, "fetch_user", down)
    assert client.get("/api/verify/auth/me", headers=bearer(tv_token("u-3"))).status_code == 503
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.external_id == "u-3")) is None


def test_an_old_unlinked_account_with_the_same_email_is_not_taken_over(client, tv_me):
    with SessionLocal() as db:
        db.add(User(email="u-4@tneuralai.com", password_hash="x"))
        db.commit()
    assert client.get("/api/verify/auth/me", headers=bearer(tv_token("u-4"))).status_code == 409


def test_media_token_only_on_file_endpoints(client, video):
    # `video` belongs to the user made by the `auth` fixture: make_user("a@x.com")
    media = tv_token("tv-a@x.com", media=True)
    assert client.get("/api/verify/auth/me", params={"mt": media}).status_code == 401  # not a login
    assert client.get("/api/verify/auth/me", headers=bearer(media)).status_code == 401  # nor as a header
    r = client.get(f"/api/verify/videos/{video}/stream", params={"mt": media})
    assert r.status_code != 401  # accepted (404 here: the test video has no file)
    # the login token in a URL is no longer accepted
    assert client.get(f"/api/verify/videos/{video}/stream", params={"mt": tv_token("tv-a@x.com")}).status_code == 401
    assert client.get(f"/api/verify/videos/{video}/stream", params={"token": tv_token("tv-a@x.com")}).status_code == 401


def test_media_token_cannot_create_a_user(client, tv_me):
    r = client.get("/api/verify/videos/1/stream", params={"mt": tv_token("brand-new", media=True)})
    assert r.status_code == 401 and tv_me == []


def test_projects_are_private_between_thinkvision_users(client):
    _, a = make_user("a@x.com")
    _, b = make_user("b@x.com")
    pid = client.post("/api/verify/projects", json={"name": "p"}, headers=a).json()["id"]
    assert client.get(f"/api/verify/projects/{pid}/videos", headers=b).status_code == 404
    assert [p["id"] for p in client.get("/api/verify/projects", headers=b).json()] == []
