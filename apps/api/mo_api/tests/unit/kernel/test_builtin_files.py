import pytest

from mo_api.kernel.sandbox.policy import SessionSandboxState
from mo_api.kernel.tools.builtin import files as F
from mo_api.kernel.tools.schema import ToolContext, ToolError


def _ctx(ws, mode=None, call="c1", **extra):
    services = dict(extra)
    if mode:
        services["sandbox_state"] = SessionSandboxState(mode, str(ws))
    return ToolContext("s1", call, str(ws), services)


async def _err(coro):
    with pytest.raises(ToolError) as exc:
        await coro
    return exc.value.code


async def test_read_write_edit_roundtrip(tmp_path):
    ctx = _ctx(tmp_path)
    assert (await F._write(ctx, F.WriteArgs(path="a/b.txt", content="x\ny\nx\n")))["bytes"] == 6
    assert await F._read(ctx, F.ReadArgs(path="a/b.txt", offset=2, limit=1)) == "2\ty"
    assert await _err(F._edit(ctx, F.EditArgs(path="a/b.txt", old_string="x", new_string="z"))) == "AMBIGUOUS"
    assert await _err(F._edit(ctx, F.EditArgs(path="a/b.txt", old_string="q", new_string="z"))) == "NO_MATCH"
    out = await F._edit(ctx, F.EditArgs(path="a/b.txt", old_string="x", new_string="z", replace_all=True))
    assert out["replacements"] == 2 and (tmp_path / "a/b.txt").read_text() == "z\ny\nz\n"
    assert await _err(F._read(ctx, F.ReadArgs(path="nope"))) == "NOT_FOUND"
    (tmp_path / "bin").write_bytes(b"a\0b")
    assert await _err(F._read(ctx, F.ReadArgs(path="bin"))) == "BINARY_FILE"


async def test_outside_workspace_and_symlink_escape(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "secret").write_text("s")
    try:
        (ws / "link").symlink_to(tmp_path / "secret")
    except OSError as exc:  # WinError 1314: no SeCreateSymbolicLinkPrivilege (non-admin Windows)
        pytest.skip(f"cannot create symlinks here: {exc}")
    ctx = _ctx(ws)
    assert await _err(F._read(ctx, F.ReadArgs(path="../secret"))) == "OUTSIDE_WORKSPACE"
    assert await _err(F._read(ctx, F.ReadArgs(path="link"))) == "OUTSIDE_WORKSPACE"
    assert await _err(F._write(ctx, F.WriteArgs(path="/etc/x", content=""))) == "OUTSIDE_WORKSPACE"


async def test_read_only_session_and_one_shot_grant(tmp_path):
    ctx = _ctx(tmp_path, "read-only")
    assert await _err(F._write(ctx, F.WriteArgs(path="f", content="1"))) == "READ_ONLY_SESSION"
    ctx.services["write_grant_once"] = "c1"
    await F._write(ctx, F.WriteArgs(path="f", content="1"))
    assert "write_grant_once" not in ctx.services
    assert await _err(F._write(ctx, F.WriteArgs(path="f", content="2"))) == "READ_ONLY_SESSION"
    assert (tmp_path / "f").read_text() == "1"


async def test_grep_glob_skip_noise(tmp_path):
    for rel in ["src/a.py", "src/b.txt", ".git/c.py", "node_modules/d.py", ".venv/e.py"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("needle\n")
    (tmp_path / "src/blob.py").write_bytes(b"needle\0")
    ctx = _ctx(tmp_path)
    assert await F._grep(ctx, F.GrepArgs(pattern="need")) == ["src/a.py:1:needle", "src/b.txt:1:needle"]
    assert await F._grep(ctx, F.GrepArgs(pattern="need", glob="*.py")) == ["src/a.py:1:needle"]
    assert await _err(F._grep(ctx, F.GrepArgs(pattern="("))) == "INVALID_PATTERN"
    assert await F._glob(ctx, F.GlobArgs(pattern="**/*.py")) == ["src/a.py", "src/blob.py"]


async def test_todo(tmp_path):
    ctx = _ctx(tmp_path)
    items = [F.TodoItem(content="a", status="in_progress"), F.TodoItem(content="b", status="pending")]
    assert len(await F._todo(ctx, F.TodoArgs(items=items))) == 2
    assert ctx.services["todos"]["s1"][0]["content"] == "a"
    items.append(F.TodoItem(content="c", status="in_progress"))
    assert await _err(F._todo(ctx, F.TodoArgs(items=items))) == "INVALID_TODO"
    assert {t.name for t in F.FILE_TOOLS} == {"read", "write", "edit", "grep", "glob", "todo"}
    assert F.READ_TOOL.parallel_safe and not F.WRITE_TOOL.parallel_safe
