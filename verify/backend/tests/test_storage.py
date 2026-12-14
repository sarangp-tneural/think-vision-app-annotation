"""Storage & Cleanup: disk and video-file usage, safe bulk deletion of the files, the per-project cleanup rule."""
from datetime import datetime, timedelta, timezone

from app import storage
from app.db import SessionLocal
from app.models import Mark, PersonCrop, Video
from tests.conftest import make_user
from tests.test_dashboard import count, project, video


def with_file(pid, name="v", *, days_ago=0, size=1000, status="ready"):
    """A video row that really has a file of `size` bytes on disk."""
    vid = video(pid, name, days_ago=days_ago, status=status)
    folder = storage.video_dir(vid)
    (folder / "original.mp4").write_bytes(b"x" * size)
    with SessionLocal() as db:
        db.get(Video, vid).file_path = str(folder / "original.mp4")
        db.get(Video, vid).file_size = size
        db.commit()
    return vid


def listing(client, auth, **q):
    return client.get("/api/verify/storage/videos", params=q, headers=auth).json()


def test_summary_counts_this_users_video_files_per_project(client, auth):
    a, b = project(client, auth, "A"), project(client, auth, "B")
    with_file(a, size=3000)
    with_file(a, size=1000)
    with_file(b, size=500)
    video(b, "no file")  # a row without files takes no space
    s = client.get("/api/verify/storage/summary", headers=auth).json()
    assert s["user_videos_bytes"] == 4500 and s["total_bytes"] >= s["used_bytes"] > 0 and s["free_bytes"] > 0
    per = {p["name"]: (p["videos"], p["bytes"]) for p in s["projects"]}
    assert per == {"A": (2, 4000), "B": (1, 500)}
    assert s["other_bytes"] == max(0, s["used_bytes"] - 4500)


def test_the_list_is_oldest_first_and_can_be_sorted_and_filtered(client, auth):
    pid = project(client, auth)
    old = with_file(pid, "old", days_ago=40, size=100)
    big = with_file(pid, "big", days_ago=10, size=900)
    new = with_file(pid, "new", days_ago=1, size=300)
    assert [i["id"] for i in listing(client, auth)["items"]] == [old, big, new]
    assert [i["id"] for i in listing(client, auth, sort="newest")["items"]] == [new, big, old]
    assert [i["id"] for i in listing(client, auth, sort="largest")["items"]] == [big, new, old]
    assert [i["id"] for i in listing(client, auth, q="BI")["items"]] == [big]
    r = listing(client, auth)
    assert r["total"] == 3 and r["total_bytes"] == 1300 and r["items"][0]["disk_bytes"] == 100 and r["items"][0]["project_name"] == "p"
    count(client, auth, big, pid, 2, 2)  # counted, and Sakshi result entered
    assert [i["id"] for i in listing(client, auth, tag="safe")["items"]] == [big]
    assert {i["id"] for i in listing(client, auth, tag="no_marks")["items"]} == {old, new}
    tags = {i["id"]: i["tags"] for i in listing(client, auth)["items"]}
    assert tags[old] == ["no_marks", "no_result"] and tags[big] == []


def test_a_video_whose_file_is_gone_or_still_recording_is_not_listed(client, auth):
    pid = project(client, auth)
    with_file(pid, "rec", status="recording")
    gone = with_file(pid, "gone")
    keep = with_file(pid, "keep")
    client.delete(f"/api/verify/videos/{gone}/file", headers=auth)
    assert [i["id"] for i in listing(client, auth)["items"]] == [keep]


def test_bulk_remove_frees_the_files_and_keeps_everything_else(client, auth):
    pid = project(client, auth)
    a, b = with_file(pid, "a", size=700), with_file(pid, "b", size=300)
    count(client, auth, a, pid, 2, 2)
    with SessionLocal() as db:
        db.add(PersonCrop(project_id=pid, video_id=a, mark_id=None, direction="in", box=[0, 0, 1, 1], file="x.jpg"))
        db.commit()
    r = client.post("/api/verify/storage/remove-files", json={"video_ids": [a, b, a, 99999]}, headers=auth).json()
    assert sorted(r["removed"]) == sorted([a, b]) and r["freed_bytes"] == 1000
    assert r["skipped"] == [{"id": 99999, "reason": "Not found"}]
    assert not storage.video_path(a).exists() and not storage.video_path(b).exists()
    with SessionLocal() as db:
        v = db.get(Video, a)
        assert v.video_removed_at is not None and v.file_path is None
        assert db.query(Mark).filter(Mark.video_id == a).count() == 2  # the marks stay
        assert db.query(PersonCrop).filter(PersonCrop.video_id == a).count() == 1  # and the people
    again = client.post("/api/verify/storage/remove-files", json={"video_ids": [a]}, headers=auth).json()
    assert again["removed"] == [] and again["skipped"][0]["reason"] == "The file was already deleted"


def test_bulk_remove_skips_recordings_and_other_peoples_videos(client, auth):
    pid = project(client, auth)
    rec = with_file(pid, "rec", status="recording")
    _, other = make_user("b@x.com")
    theirs = with_file(project(client, other, "theirs"), "theirs")
    r = client.post("/api/verify/storage/remove-files", json={"video_ids": [rec, theirs]}, headers=auth).json()
    assert r["removed"] == [] and {s["id"]: s["reason"] for s in r["skipped"]} == {rec: "Still recording or being saved", theirs: "Not found"}
    assert storage.video_path(rec).exists() and storage.video_path(theirs).exists()
    assert listing(client, other)["total"] == 1 and client.get("/api/verify/storage/summary", headers=other).json()["user_videos_bytes"] == 1000


def test_the_cleanup_rule_only_offers_old_files_of_counted_videos(client, auth):
    pid = project(client, auth)
    old_counted = with_file(pid, "old counted", days_ago=60, size=400)
    old_uncounted = with_file(pid, "old uncounted", days_ago=60, size=500)
    new_counted = with_file(pid, "new counted", days_ago=2, size=600)
    for v in (old_counted, new_counted):
        count(client, auth, v, pid, 1, None)
    assert client.get("/api/verify/storage/clean-preview", params={"project_id": pid}, headers=auth).json() == {"days": None, "items": [], "total_bytes": 0}  # no rule yet
    assert client.patch(f"/api/verify/projects/{pid}", json={"cleanup_days": 30}, headers=auth).json()["cleanup_days"] == 30
    p = client.get("/api/verify/storage/clean-preview", params={"project_id": pid}, headers=auth).json()
    assert p["days"] == 30 and [i["id"] for i in p["items"]] == [old_counted] and p["total_bytes"] == 400
    assert old_uncounted and new_counted
    assert client.patch(f"/api/verify/projects/{pid}", json={"cleanup_days": 0}, headers=auth).json()["cleanup_days"] is None  # 0 = off
    assert client.patch(f"/api/verify/projects/{pid}", json={"cleanup_days": -1}, headers=auth).status_code == 422
    _, other = make_user("c@x.com")
    assert client.get("/api/verify/storage/clean-preview", params={"project_id": pid}, headers=other).status_code == 404


def test_requires_login(client):
    assert client.get("/api/verify/storage/summary").status_code == 401
    assert client.post("/api/verify/storage/remove-files", json={"video_ids": [1]}).status_code == 401
