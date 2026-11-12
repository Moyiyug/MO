import os
from pathlib import Path

import pytest

from mo_api.repro import sources


def test_snapshot_is_independent_and_excludes_private_files(tmp_path):
    original = tmp_path / "中文 项目"
    original.mkdir()
    (original / "demo.py").write_text("print(1)")
    (original / ".env").write_text("SECRET")
    (original / "model.safetensors").write_text("weights")
    store = sources.SourceStore(tmp_path / "store")
    preview = store.preview(original)
    assert [entry["path"] for entry in preview["entries"]] == ["demo.py"]
    snapshot = store.import_source(preview["preview_id"], preview["manifest_hash"])
    assert "source_id" in snapshot and str(original) not in repr(snapshot)
    destination = store.copy_to(snapshot["source_id"], tmp_path / "run")
    (destination / "demo.py").write_text("changed")
    assert (original / "demo.py").read_text() == "print(1)"
    assert store.copy_to(snapshot["source_id"], tmp_path / "run2").joinpath("demo.py").read_text() == "print(1)"


@pytest.mark.skipif(os.name != "nt", reason="Windows directory rename errors")
@pytest.mark.parametrize("busy_attempts", [1, 4])
def test_snapshot_publish_handles_windows_access_denied(tmp_path, monkeypatch, busy_attempts):
    original = tmp_path / "source"
    original.mkdir()
    (original / "demo.py").write_text("print(1)", encoding="utf-8")
    store = sources.SourceStore(tmp_path / "store")
    preview = store.preview(original)
    source_id = preview["preview_id"]
    target = store.root / source_id
    rename = Path.rename
    attempts = []

    def deny_staged_publish(staged, destination):
        if destination == target:
            attempts.append(staged)
            if busy_attempts == 1 and len(attempts) == 1:
                # This native file handle omits delete sharing until the rename returns.
                with (staged / "content" / "demo.py").open("rb"):
                    return rename(staged, destination)
            if len(attempts) <= busy_attempts:
                raise OSError(13, "access denied", str(staged), 5)
        return rename(staged, destination)

    monkeypatch.setattr(Path, "rename", deny_staged_publish)
    if busy_attempts == 1:
        snapshot = store.import_source(source_id, preview["manifest_hash"])
        assert snapshot["manifest_hash"] == preview["manifest_hash"]
        assert len(attempts) == 2 and attempts[0] == attempts[1]
        assert (target / "content" / "demo.py").is_file()
    else:
        with pytest.raises(sources.SourceError) as error:
            store.import_source(source_id, preview["manifest_hash"])
        assert error.value.code == "SOURCE_IMPORT_FAILED"
        assert len(attempts) == 4 and not target.exists()
        assert not list(store.root.glob(".import-*"))
        snapshot = store.import_source(source_id, preview["manifest_hash"])
        assert snapshot["source_id"] == source_id


def test_import_refuses_unreadable_existing_destination(tmp_path):
    original = tmp_path / "source"
    original.mkdir()
    (original / "demo.py").write_text("print(1)", encoding="utf-8")
    store = sources.SourceStore(tmp_path / "store")
    preview = store.preview(original)
    target = store.root / preview["preview_id"]
    target.mkdir(parents=True)
    with pytest.raises(sources.SourceError) as error:
        store.import_source(preview["preview_id"], preview["manifest_hash"])
    assert error.value.code == "SOURCE_PREVIEW_INVALID"
    assert not list(target.iterdir())


def test_import_reuses_snapshot_published_before_preview_lookup(tmp_path, monkeypatch):
    original = tmp_path / "source"
    original.mkdir()
    (original / "demo.py").write_text("print(1)", encoding="utf-8")
    store = sources.SourceStore(tmp_path / "store")
    preview = store.preview(original)
    source_id, manifest_hash = preview["preview_id"], preview["manifest_hash"]
    lookup = store._existing_snapshot
    winner = None

    def publish_between_lookups(request_id, request_hash):
        nonlocal winner
        current = lookup(request_id, request_hash)
        with monkeypatch.context() as during_publish:
            during_publish.setattr(store, "_existing_snapshot", lookup)
            if current is None and winner is None:
                winner = store.import_source(source_id, manifest_hash)
        return current

    monkeypatch.setattr(store, "_existing_snapshot", publish_between_lookups)
    assert store.import_source(source_id, manifest_hash) == winner


def test_import_does_not_create_storage_through_linked_ancestor(tmp_path):
    original = tmp_path / "source"
    original.mkdir()
    (original / "demo.py").write_text("print(1)", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    linked_parent = tmp_path / "linked"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(linked_parent))
    else:
        linked_parent.symlink_to(outside, target_is_directory=True)

    try:
        store = sources.SourceStore(linked_parent / "new" / "store")
        preview = store.preview(original)
        with pytest.raises(sources.SourceError) as error:
            store.import_source(preview["preview_id"], preview["manifest_hash"])
        assert error.value.code == "SOURCE_UNSUPPORTED"
        assert not (outside / "new").exists()
    finally:
        if os.name == "nt":
            linked_parent.rmdir()
        else:
            linked_parent.unlink()


@pytest.mark.skipif(os.name != "nt", reason="Windows directory rename errors")
def test_publish_reports_changed_staging_after_windows_backoff(tmp_path, monkeypatch):
    original = tmp_path / "source"
    original.mkdir()
    (original / "demo.py").write_text("print(1)", encoding="utf-8")
    store = sources.SourceStore(tmp_path / "store")
    preview = store.preview(original)
    source_id, manifest_hash = preview["preview_id"], preview["manifest_hash"]
    target = store.root / source_id
    rename = Path.rename
    blocked = []

    def deny_first_publish(staged, destination):
        if destination == target and not blocked:
            blocked.append(staged)
            raise OSError(13, "access denied", str(staged), 5)
        return rename(staged, destination)

    def move_staging(_delay):
        staged, = blocked
        rename(staged, staged.with_name("displaced"))

    monkeypatch.setattr(Path, "rename", deny_first_publish)
    monkeypatch.setattr(sources, "sleep", move_staging)
    with pytest.raises(sources.SourceError) as error:
        store.import_source(source_id, manifest_hash)
    assert error.value.code == "SOURCE_CHANGED"
    assert not target.exists()
    assert store.import_source(source_id, manifest_hash)["source_id"] == source_id


def test_changed_preview_is_refused(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    entry = original / "demo.py"
    entry.write_text("first")
    store = sources.SourceStore(tmp_path / "store")
    preview = store.preview(original)
    entry.write_text("second")
    with pytest.raises(sources.SourceError, match="预览"):
        store.import_source(preview["preview_id"], preview["manifest_hash"])


def test_source_limit_and_unc(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    (original / "data.txt").write_text("12345")
    store = sources.SourceStore(tmp_path / "store", max_bytes=4)
    with pytest.raises(sources.SourceError) as error:
        store.preview(original)
    assert error.value.code == "SOURCE_TOO_LARGE"
    with pytest.raises(sources.SourceError) as error:
        store.preview("//server/share")
    assert error.value.code == "SOURCE_UNSUPPORTED"


def test_external_symlink_is_refused(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    try:
        (original / "escape").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("host does not permit creating symlinks")
    with pytest.raises(sources.SourceError) as error:
        sources.SourceStore(tmp_path / "store").preview(original)
    assert error.value.code == "SOURCE_UNSUPPORTED"

def test_https_preview_freezes_checkout_across_restart(tmp_path, monkeypatch):
    store_root = tmp_path / "store"
    url = "https://github.com/owner/repo"

    def clone(repo_url, destination):
        assert repo_url == url
        destination.mkdir()
        (destination / "example.py").write_text("print(10)")
        (destination / ".git").mkdir()
        return "a" * 40

    monkeypatch.setattr(sources, "clone_https", clone)
    preview = sources.SourceStore(store_root).preview_https(url)
    assert preview["repo_url"] == url and preview["commit"] == "a" * 40
    assert [entry["path"] for entry in preview["entries"]] == ["example.py"]
    restarted = sources.SourceStore(store_root)
    imported = restarted.import_source(preview["preview_id"], preview["manifest_hash"])
    assert imported["commit"] == preview["commit"]
    assert restarted.copy_to(imported["source_id"], tmp_path / "run").joinpath("example.py").exists()


@pytest.mark.parametrize("url", [
    "https://user@github.com/owner/repo",
    "https://github.com/owner/repo?access_token=hidden",
    "https://127.0.0.1/owner/repo",
    "file:///tmp/local",
])
def test_clone_refuses_untrusted_address_without_running_git(tmp_path, monkeypatch, url):
    def unexpected(*args, **kwargs):
        pytest.fail("Git must not run for rejected inputs")

    monkeypatch.setattr(sources.subprocess, "run", unexpected)
    with pytest.raises(sources.SourceError):
        sources.clone_https(url, tmp_path / "checkout")
def test_workspace_hash_ignores_runtime_but_detects_source_change(tmp_path):
    from mo_api.repro.sources import SourceStore
    source = tmp_path / "source"
    source.mkdir()
    (source / "main.py").write_text("print(1)\n", encoding="utf-8")
    store = SourceStore(tmp_path / "store")
    preview = store.preview(source)
    snapshot = store.import_source(preview["preview_id"], preview["manifest_hash"])
    workspace = tmp_path / "workspace"
    store.copy_to(snapshot["source_id"], workspace)
    (workspace / ".mo").mkdir()
    (workspace / ".mo" / "report.md").write_text("runtime", encoding="utf-8")
    assert store.workspace_manifest_hash(workspace) == snapshot["manifest_hash"]
    (workspace / "injected.py").write_text("print(2)\n", encoding="utf-8")
    assert store.workspace_manifest_hash(workspace) != snapshot["manifest_hash"]


def test_directory_changed_to_junction_during_scan_is_refused(tmp_path, monkeypatch):
    import os
    original = tmp_path / "original"
    child = original / "child"
    child.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("not authorized", encoding="utf-8")
    real_scandir = os.scandir
    swapped = False

    def scan(path):
        nonlocal swapped
        if Path(path) == child and not swapped:
            swapped = True
            child.rename(original / "before")
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(outside), str(child))
            else:
                child.symlink_to(outside, target_is_directory=True)
        return real_scandir(path)

    monkeypatch.setattr(sources.os, "scandir", scan)
    try:
        with pytest.raises(sources.SourceError):
            sources.SourceStore(tmp_path / "store").preview(original)
    finally:
        if swapped:
            if os.name == "nt":
                child.rmdir()
            else:
                child.unlink()
