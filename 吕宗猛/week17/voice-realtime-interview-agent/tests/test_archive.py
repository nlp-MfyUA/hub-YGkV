from concurrent.futures import ThreadPoolExecutor

import pytest

import storage.archive as storage


def test_atomic_writes_and_legacy_detail(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ARCHIVE_ROOT", tmp_path)
    archive = storage.SessionArchive.create()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n: archive.write_json("value.json", {"n": n}), range(24)))
    assert archive.read_json("value.json")["n"] in range(24)
    assert not list(archive.path.glob("*.tmp"))
    assert archive.detail()["metadata"]["session_id"] == archive.id
    assert storage.list_archives()[0]["session_id"] == archive.id


def test_invalid_archive_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ARCHIVE_ROOT", tmp_path)
    with pytest.raises(ValueError):
        storage.SessionArchive("../out")
    with pytest.raises(ValueError):
        storage.SessionArchive.create().write_text("../other.txt", "x")
