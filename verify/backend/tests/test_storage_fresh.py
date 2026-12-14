def test_storage_summary_works_before_any_video_exists(client, auth, tmp_path):
    """A fresh install has no data folder yet: the Storage page must show 0 bytes, not a 500."""
    from app.config import settings
    assert not settings.data_dir.exists()
    r = client.get("/api/verify/storage/summary", headers=auth)
    assert r.status_code == 200, r.text
