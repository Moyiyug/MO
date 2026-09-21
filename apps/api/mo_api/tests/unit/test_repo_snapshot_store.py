"""T2 material snapshot store: roundtrip, tamper, and path boundary (F-004/F-009)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from mo_api.models.repo import RepoDigest
from mo_api.storage.repo_snapshot_store import RepoSnapshotError, RepoSnapshotStore


def _digest(**overrides: object) -> RepoDigest:
    payload: dict[str, object] = {
        "summary": "s",
        "tree": "README.md\nsrc/a.py",
        "content": {"README.md": "说明", "src/a.py": "print(1)"},
        "source_uri": "https://github.com/o/r",
    }
    payload.update(overrides)
    return RepoDigest.model_validate(payload)


def _assert_public_snapshot_error(
    exc: RepoSnapshotError, tmp_path: Path, code: str
) -> None:
    assert exc.code == code
    assert str(exc) == code
    assert exc.args == (code,)
    assert exc.__cause__ is None
    message = str(exc)
    assert str(tmp_path) not in message
    assert "repo_ingest" not in message
    assert "json.gz" not in message
    assert "\\" not in message
    assert "/" not in message


def test_snapshot_roundtrip_preserves_all_material(tmp_path):
    from mo_api.models.repo import RepoDigest
    from mo_api.storage.repo_snapshot_store import RepoSnapshotStore
    digest = RepoDigest(summary="s", tree="README.md\nsrc/a.py",
        content={"README.md": "说明", "src/a.py": "print(1)"},
        source_uri="https://github.com/o/r")
    store = RepoSnapshotStore(tmp_path)
    ref = store.save("task-a", digest)
    assert store.load("task-a", ref).model_dump() == digest.model_dump()


def test_snapshot_ref_is_content_addressed_under_task_dir(tmp_path) -> None:
    store = RepoSnapshotStore(tmp_path)
    digest = _digest()
    same_bytes_other_uri = _digest(
        content={"README.md": "same"},
        source_uri="https://github.com/o/other",
    )
    same_bytes = _digest(
        content={"README.md": "same"},
        source_uri="https://github.com/o/r",
    )
    ref = store.save("task-a", digest)
    again = store.save("task-a", digest)
    other_task = store.save("task-b", digest)
    other_uri = store.save("task-a", same_bytes_other_uri)
    sibling = store.save("task-b", same_bytes)

    assert again == ref == other_task
    assert other_uri != ref
    assert sibling != other_uri
    assert sibling == store.save("task-b", same_bytes)
    snap_dir = tmp_path / "task-a" / "repo_ingest" / "snapshots"
    assert {path.name for path in snap_dir.iterdir()} == {
        f"{ref}.json.gz",
        f"{other_uri}.json.gz",
    }
    assert store.load("task-b", other_task).model_dump() == digest.model_dump()
    with pytest.raises(RepoSnapshotError) as missing:
        store.load("task-c", ref)
    _assert_public_snapshot_error(missing.value, tmp_path, "SNAPSHOT_INVALID")


@pytest.mark.parametrize(
    ("case", "expected_code"),
    [
        ("gzip_tamper", "SNAPSHOT_INVALID"),
        ("hash_mismatch", "SNAPSHOT_INVALID"),
        ("dotdot_task", "SNAPSHOT_INVALID"),
        ("dotdot_ref", "SNAPSHOT_INVALID"),
        ("temp_file", "SNAPSHOT_INVALID"),
        ("disk_write_failure", "SNAPSHOT_WRITE_FAILED"),
    ],
)
def test_snapshot_rejects_tamper_escape_and_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, expected_code: str
) -> None:
    store = RepoSnapshotStore(tmp_path)
    digest = _digest()

    if case == "disk_write_failure":
        def _boom(src: object, dst: object) -> None:
            raise OSError(28, "No space left on device", str(tmp_path / "secret-path"))

        monkeypatch.setattr(os, "replace", _boom)
        with pytest.raises(RepoSnapshotError) as caught:
            store.save("task-a", digest)
        _assert_public_snapshot_error(caught.value, tmp_path, expected_code)
        snap_dir = tmp_path / "task-a" / "repo_ingest" / "snapshots"
        if snap_dir.exists():
            assert list(snap_dir.glob("*.json.gz")) == []
            assert list(snap_dir.glob("*.tmp")) == []
        return

    if case == "dotdot_task":
        with pytest.raises(RepoSnapshotError) as caught:
            store.save("../outside", digest)
        _assert_public_snapshot_error(caught.value, tmp_path, expected_code)
        assert not (tmp_path.parent / "outside").exists()
        assert list(tmp_path.rglob("*.json.gz")) == []
        return

    ref = store.save("task-a", digest)
    snap_path = tmp_path / "task-a" / "repo_ingest" / "snapshots" / f"{ref}.json.gz"

    if case == "gzip_tamper":
        blob = bytearray(snap_path.read_bytes())
        blob[-1] ^= 0xFF
        snap_path.write_bytes(bytes(blob))
        with pytest.raises(RepoSnapshotError) as caught:
            store.load("task-a", ref)
    elif case == "hash_mismatch":
        other = _digest(summary="tampered")
        other_ref = store.save("task-b", other)
        other_path = (
            tmp_path / "task-b" / "repo_ingest" / "snapshots" / f"{other_ref}.json.gz"
        )
        snap_path.write_bytes(other_path.read_bytes())
        with pytest.raises(RepoSnapshotError) as caught:
            store.load("task-a", ref)
    elif case == "dotdot_ref":
        with pytest.raises(RepoSnapshotError) as caught:
            store.load("task-a", "../" + ref)
    elif case == "temp_file":
        temp = snap_path.with_name(snap_path.name + ".tmp")
        temp.write_bytes(b"partial-snapshot")
        with pytest.raises(RepoSnapshotError) as caught:
            store.load("task-a", ref + ".tmp")
    else:
        raise AssertionError(case)

    _assert_public_snapshot_error(caught.value, tmp_path, expected_code)
