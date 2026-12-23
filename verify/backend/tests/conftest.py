import os

os.environ["DATABASE_URL"] = "postgresql+psycopg://sakshi:sakshi@localhost:5442/sakshi_test"
os.environ["CELERY_EAGER"] = "true"
os.environ["VIDEO_ENCODER"] = "cpu"  # the same results on every machine; the GPU tests turn it on with a fake ffmpeg
os.environ["THINKVISION_JWT_SECRET"] = "test-thinkvision-secret-0123456789abcdef"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import control, liveness, worker
from tests.fakeredis import FakeRedis
from app.config import settings
from app.db import Base, engine
from app.main import app
from app.models import User
from app.db import SessionLocal


@pytest.fixture(scope="session", autouse=True)
def _db():
    admin = create_engine(settings.database_url.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.execute(text("select 1 from pg_database where datname='sakshi_test'")).scalar():
            c.execute(text("create database sakshi_test"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setattr(control, "_client", FakeRedis())  # never the real Redis
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "rtsp_relay", False)  # tests never talk to a real mediamtx (test_relay.py turns it on with a fake)
    # never run real ffmpeg tasks from API tests
    monkeypatch.setattr(worker, "enqueue", lambda task, vid: None)
    # API tests must not ask the real broker which workers are alive: by default every recording counts as live
    monkeypatch.setattr(liveness, "live_among", lambda ids, celery_app=None: set(ids))
    yield
    with engine.begin() as c:
        c.execute(text("truncate users, projects, videos, marks, marking_types, sakshi_results, user_settings, person_crops restart identity cascade"))


@pytest.fixture
def client():
    return TestClient(app)


def tv_token(sub: str, media: bool = False, hours: float = 1) -> str:
    """A token like ThinkVision's create_token / create_media_token (backend/server.py)."""
    import jwt
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    payload = {"sub": sub, "iat": int(now.timestamp()), "exp": now + timedelta(hours=hours)}
    if media:
        payload["aud"] = "media"
    return jwt.encode(payload, settings.thinkvision_jwt_secret, algorithm="HS256")


def make_user(email="a@x.com"):
    """A Verify user linked to a ThinkVision user id; returns (verify user id, auth header)."""
    with SessionLocal() as db:
        u = User(email=email, external_id=f"tv-{email}")
        db.add(u)
        db.commit()
        return u.id, {"Authorization": f"Bearer {tv_token(u.external_id)}"}


@pytest.fixture
def auth():
    return make_user()[1]


@pytest.fixture
def video(client, auth):
    pid = client.post("/api/verify/projects", json={"name": "p"}, headers=auth).json()["id"]
    from app.models import Video
    with SessionLocal() as db:
        v = Video(project_id=pid, name="v", source="upload", status="ready", duration_s=100)
        db.add(v)
        db.commit()
        return v.id
