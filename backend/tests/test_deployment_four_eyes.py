"""Four-eyes rule: whoever worked on a pipeline run cannot approve it (owner override only when nobody else can)."""
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from _inprocess import fresh_db, get_client  # noqa: E402

NOW = datetime.now(timezone.utc).isoformat()


@pytest.fixture(scope="module")
def db():
    yield fresh_db()


@pytest.fixture(scope="module")
def client(db):
    return get_client()


def _register(client, name):
    r = client.post("/api/auth/register", json={"email": f"{name}@example.com", "password": "pw123456", "name": name})
    assert r.status_code == 200, r.text
    return r.json()["user"]["id"], {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def world(client, db):
    w = {}
    w["a_id"], w["a"] = _register(client, "fe-owner")
    w["b_id"], w["b"] = _register(client, "fe-admin")
    team = next(t for t in client.get("/api/teams", headers=w["a"]).json() if t["is_personal"])
    w["tid"] = team["id"]
    w["pid"] = client.post("/api/projects", json={"name": "FE", "team_id": team["id"]}, headers=w["a"]).json()["id"]
    assert client.post(f"/api/teams/{team['id']}/invite", json={"email": "fe-admin@example.com", "role": "admin"},
                       headers=w["a"]).status_code == 200
    return w


def _run(db, world, created_by=None, stage_users=(), status="awaiting_approval", **extra):
    rid = str(uuid.uuid4())
    doc = {"id": rid, "project_id": world["pid"], "pipeline_id": "pl", "run_type": "merge", "status": status, "busy": False,
           "stage_history": [{"stage": "testing", "status": "succeeded", "started_at": NOW, **({"started_by": u} if u else {})}
                             for u in stage_users] or [{"stage": "testing", "status": "succeeded", "started_at": NOW}],
           "created_at": NOW, "updated_at": NOW, **extra}
    if created_by:
        doc["created_by"] = created_by
    db.pipeline_runs.insert_one(doc)
    return rid


def _approve(client, world, who, rid, **body):
    return client.post(f"/api/pipeline/runs/{rid}/approve", json=body, headers=world[who])


def test_creator_cannot_approve_but_another_admin_can(client, db, world):
    rid = _run(db, world, created_by=world["a_id"])
    r = _approve(client, world, "a", rid)
    assert r.status_code == 403 and "another owner or admin" in r.json()["detail"].lower()
    r = _approve(client, world, "b", rid)
    assert r.status_code == 200, r.text
    assert r.json()["approval"]["four_eyes"] == "independent" and r.json()["approval"]["decided_by"] == world["b_id"]


def test_someone_who_only_ran_a_stage_is_blocked_too(client, db, world):
    rid = _run(db, world, created_by=world["a_id"], stage_users=[world["b_id"]])
    assert _approve(client, world, "b", rid).status_code == 403


def test_override_refused_while_another_admin_could_approve(client, db, world):
    rid = _run(db, world, created_by=world["a_id"])
    r = _approve(client, world, "a", rid, override=True, reason="urgent")
    assert r.status_code == 403
    assert client.get(f"/api/pipeline/runs/{rid}", headers=world["a"]).json()["approval_gate"] == {
        "blocked": True, "reason": "You worked on this run, so another owner or admin must approve it.", "can_override": False}


def test_sole_owner_override_needs_reason_and_is_logged(client, db, world):
    rid = _run(db, world, created_by=world["a_id"], stage_users=[world["b_id"]])  # both worked on it: nobody independent is left
    gate = client.get(f"/api/pipeline/runs/{rid}", headers=world["a"]).json()["approval_gate"]
    assert gate["blocked"] and gate["can_override"]
    assert _approve(client, world, "a", rid).status_code == 403
    assert _approve(client, world, "a", rid, override=True, reason="  ").status_code == 400
    r = _approve(client, world, "a", rid, override=True, reason="Only admin on shift")
    assert r.status_code == 200, r.text
    ap = r.json()["approval"]
    assert ap["four_eyes"] == "override" and ap["override_reason"] == "Only admin on shift"
    assert db.activity_log.find_one({"action": "pipeline_run_approved_override", "meta.run_id": rid})


def test_admin_cannot_use_override(client, db, world):
    rid = _run(db, world, created_by=world["b_id"], stage_users=[world["a_id"]])
    r = _approve(client, world, "b", rid, override=True, reason="please")  # b is an admin, not the owner
    assert r.status_code == 403


def test_legacy_run_without_recorded_users_still_approves(client, db, world):
    rid = _run(db, world)
    r = _approve(client, world, "a", rid)
    assert r.status_code == 200 and r.json()["approval"]["four_eyes"] == "unverified_legacy"


def test_deploying_refuses_a_run_approved_by_a_contributor(client, db, world):
    rid = _run(db, world, created_by=world["a_id"], status="awaiting_approval",
               approval={"decision": "approved", "decided_by": world["a_id"], "decided_at": NOW})
    r = client.post(f"/api/pipeline/runs/{rid}/stage/deploying", json={}, headers=world["a"])
    assert r.status_code == 403 and "different owner or admin" in r.json()["detail"]


def test_rejecting_your_own_run_still_works(client, db, world):
    rid = _run(db, world, created_by=world["a_id"])
    r = client.post(f"/api/pipeline/runs/{rid}/reject", json={"note": "withdrawn"}, headers=world["a"])
    assert r.status_code == 200 and r.json()["status"] == "rejected"
