"""Stay time and bounce rate from matched IN/OUT pictures (pure maths, then the endpoint)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from app.visits import build_visits

T0 = datetime(2026, 12, 1, 7, 55, tzinfo=timezone.utc)


def crop(id, direction, minutes, matched=None, source=None, video=1):
    return NS(id=id, direction=direction, clock_at=None if minutes is None else T0 + timedelta(minutes=minutes),
              matched_crop_id=matched, match_source=source, video_id=video, video_name=f"v{video}")


def test_stay_is_real_time_between_the_matched_pictures_and_short_ones_bounce():
    crops = [crop(1, "in", 0), crop(2, "in", 1), crop(3, "in", 2),
             crop(11, "out", 1, matched=1, source="reviewer"),   # stayed 1 min: bounce (limit 2 min)
             crop(12, "out", 11, matched=2, source="reviewer"),  # stayed 10 min
             crop(13, "out", 12, matched=3, source="reviewer")]  # stayed 10 min
    r = build_visits(crops, 120)
    s = r["stats"]
    assert [v["stay_s"] for v in r["visits"]] == [60, 600, 600]
    assert (s["matched"], s["bounced"], s["bounce_rate"]) == (3, 1, round(1 / 3, 4))
    assert s["average_s"] == 420.0 and s["median_s"] == 600 and s["shortest_s"] == 60 and s["longest_s"] == 600
    assert build_visits(crops, 30)["stats"]["bounced"] == 0  # the limit is the project's: a shorter one changes the rate
    assert build_visits(crops, 600)["stats"]["bounced"] == 1  # exactly the limit is not a bounce (stay < limit)
    assert build_visits(crops, 601)["stats"]["bounced"] == 3


def test_unmatched_and_unchecked_are_counted_apart_and_never_in_the_rate():
    crops = [crop(1, "in", 0), crop(2, "in", 1), crop(3, "in", 2),
             crop(11, "out", 5, matched=1, source="reviewer"),
             crop(12, "out", 6, source="none"),   # checked: no IN found
             crop(13, "out", 7)]                   # not checked yet
    s = build_visits(crops, 120)["stats"]
    assert (s["matched"], s["still_inside"], s["out_no_in"], s["out_unchecked"]) == (1, 2, 1, 1)
    assert s["bounce_rate"] == 0.0
    assert build_visits([], 120)["stats"]["bounce_rate"] is None  # no visits: no rate, not 0%


def test_missing_clock_or_backwards_pairs_are_problems_not_visits():
    crops = [crop(1, "in", 5), crop(2, "in", None), crop(3, "in", 0),
             crop(11, "out", 4, matched=1, source="reviewer"),     # OUT before its IN
             crop(12, "out", 9, matched=2, source="reviewer"),     # the IN has no real time
             crop(13, "out", 9, matched=3, source="reviewer")]
    r = build_visits(crops, 120)
    assert [v["out_id"] for v in r["visits"]] == [13]
    assert sorted((p["out_id"], p["why"]) for p in r["problems"]) == [(11, "out_before_in"), (12, "no_clock")]
    assert r["stats"]["still_inside"] == 0  # all three INs were claimed by an OUT (even a bad pair is not "still inside")


# ---- through the API ----
from app.db import SessionLocal  # noqa: E402
from app.models import PersonCrop, Video  # noqa: E402


def make(client, auth, started=None):
    pid = client.post("/api/verify/projects", json={"name": "shop"}, headers=auth).json()["id"]
    with SessionLocal() as db:
        v = Video(project_id=pid, name="door.mp4", source="upload", status="ready", duration_s=1000, started_at=started)
        db.add(v)
        db.flush()
        ins = [PersonCrop(project_id=pid, video_id=v.id, video_name="door.mp4", time_s=t, direction="in", box=[0, 0, 1, 1], track=[], file="") for t in (10, 20)]
        outs = [PersonCrop(project_id=pid, video_id=v.id, video_name="door.mp4", time_s=t, direction="out", box=[0, 0, 1, 1], track=[], file="") for t in (70, 620)]
        db.add_all(ins + outs)
        db.flush()
        outs[0].matched_crop_id, outs[0].match_source = ins[0].id, "reviewer"   # stayed 60 s
        outs[1].matched_crop_id, outs[1].match_source = ins[1].id, "reviewer"   # stayed 600 s
        db.commit()
        return pid, v.id


def test_real_time_comes_from_recorded_at_and_changes_with_it(client, auth):
    pid, vid = make(client, auth)
    r = client.get(f"/api/verify/videos/{vid}/visits", headers=auth).json()
    assert r["started_at"] is None and r["visits"] == [] and {p["why"] for p in r["problems"]} == {"no_clock"}  # no real time yet
    r = client.patch(f"/api/verify/videos/{vid}", json={"started_at": "2026-12-01T07:55:00Z"}, headers=auth)
    assert r.status_code == 200 and r.json()["started_at"].startswith("2026-12-01T07:55:00")
    r = client.get(f"/api/verify/videos/{vid}/visits", headers=auth).json()
    assert [v["stay_s"] for v in r["visits"]] == [60, 600] and r["visits"][0]["in_at"].startswith("2026-12-01T07:55:10")
    assert r["stats"]["matched"] == 2 and r["stats"]["bounce_rate"] == 0.5 and r["bounce_s"] == 120
    client.patch(f"/api/verify/projects/{pid}", json={"bounce_s": 30}, headers=auth)  # the shop's own bounce time
    assert client.get(f"/api/verify/videos/{vid}/visits", headers=auth).json()["stats"]["bounce_rate"] == 0.0
    client.patch(f"/api/verify/videos/{vid}", json={"started_at": "2026-12-02T09:00:00+05:30"}, headers=auth)  # moved: every picture follows
    with SessionLocal() as db:
        assert {c.clock_at.isoformat() for c in db.query(PersonCrop).filter(PersonCrop.direction == "in")} == {"2026-12-02T03:30:10+00:00", "2026-12-02T03:30:20+00:00"}
    client.patch(f"/api/verify/videos/{vid}", json={"started_at": None}, headers=auth)
    assert client.get(f"/api/verify/videos/{vid}/visits", headers=auth).json()["stats"]["matched"] == 0


def test_the_stay_survives_deleting_the_video(client, auth):
    pid, vid = make(client, auth, started=T0)
    client.patch(f"/api/verify/videos/{vid}", json={"started_at": T0.isoformat()}, headers=auth)  # fills clock_at
    assert client.delete(f"/api/verify/videos/{vid}", headers=auth).status_code == 204
    with SessionLocal() as db:
        got = sorted(c.clock_at for c in db.query(PersonCrop).filter(PersonCrop.direction == "out"))
        assert got == [T0 + timedelta(seconds=70), T0 + timedelta(seconds=620)]  # the real time was copied onto the pictures


def test_validation_and_ownership(client, auth):
    pid, vid = make(client, auth)
    assert client.patch(f"/api/verify/videos/{vid}", json={"started_at": "2026-12-01T07:55:00"}, headers=auth).status_code == 422  # no zone
    assert client.patch(f"/api/verify/videos/{vid}", json={"started_at": "1999-01-01T00:00:00Z"}, headers=auth).status_code == 422
    assert client.patch(f"/api/verify/projects/{pid}", json={"bounce_s": 4}, headers=auth).status_code == 422
    assert client.patch(f"/api/verify/projects/{pid}", json={"bounce_s": 90000}, headers=auth).status_code == 422
    assert client.get(f"/api/verify/projects", headers=auth).json()[0]["bounce_s"] == 120
    assert client.get(f"/api/verify/videos/{vid}/visits").status_code == 401
    assert client.patch("/api/verify/videos/99999", json={"started_at": None}, headers=auth).status_code == 404


def test_upload_can_carry_recorded_at(client, auth):
    pid = client.post("/api/verify/projects", json={"name": "p"}, headers=auth).json()["id"]
    r = client.post(f"/api/verify/projects/{pid}/videos/upload", files={"file": ("a 2026-12-01 07_55.mp4", b"not a real video")},
                    data={"recorded_at": "2026-12-01T07:55:00+05:30"}, headers=auth)
    assert r.status_code == 201 and r.json()["started_at"].startswith("2026-12-01T02:25:00")
    bad = client.post(f"/api/verify/projects/{pid}/videos/upload", files={"file": ("b.mp4", b"x")}, data={"recorded_at": "yesterday"}, headers=auth)
    assert bad.status_code == 422
