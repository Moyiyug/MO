"""End-to-end service scenario with a scripted model: plan → ask_user pause → answer resume
→ verified run → evidence-capped verdict → report; same session (append-only) across rounds."""
import asyncio
import json
import sys

import pytest

from mo_api.kernel.messages import ProviderReply, ToolCall
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.sandbox.seam import ConfinedArgv, SandboxProvider
from mo_api.kernel.session.store import SessionStore
from mo_api.repro import service as svc_mod
from mo_api.repro.service import ReproError, ReproService


class PassBackend:
    name = "pass"

    def available(self):
        return True

    def confine(self, argv, policy):
        return ConfinedArgv(list(argv), "partial", ())


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "README.md").write_text("# demo\n| Model | Accuracy |\n|---|---|\n| ours | 0.9 |\n")
    (root / "demo" / "train.py").write_text("print('accuracy: 0.91')\n")
    monkeypatch.setenv("MO_KERNEL_WORKSPACE_ROOT", str(root))
    monkeypatch.setattr("mo_api.kernel.permissions.setup.default_provider", lambda: SandboxProvider([PassBackend()]))
    monkeypatch.setattr(svc_mod.ReproRun, "_db", lambda self, fn: None)
    monkeypatch.setattr(svc_mod.ReproService, "_db_list", lambda self: [])
    return root


def call(cid, name, args):
    return ProviderReply(None, tool_calls=(ToolCall(cid, name, args),))


def test_rejects_bad_input(env):
    s = ReproService()
    for url, code in (("", "REPO_REQUIRED"), ("ftp://x", "BAD_REPO_URL")):
        with pytest.raises(ReproError) as e:
            asyncio.run(s.create(url, provider=ScriptedProvider([])))
        assert e.value.code == code


def test_pause_answer_resume_verified_report(env, tmp_path):
    py = sys.executable.replace("\\", "/")
    experiment = [py, "-c", "import os;print('tok', os.environ.get('HF_TOKEN'));exec(open('train.py').read())"]
    provider = ScriptedProvider([
        call("c1", "repro_stage", {"stage": "plan"}),
        call("c2", "ask_user", {"cards": [
            {"id": "q_exp", "kind": "choice", "topic": "experiment", "question": "复现哪个实验？",
             "options": [{"value": "main", "label": "主实验"}, {"value": "abl", "label": "消融"}]},
            {"id": "q_tok", "kind": "secret", "topic": "credential", "question": "HF token？", "remember": "none"}]}),
        # round 2 (after answers)
        call("c3", "repro_stage", {"stage": "probe"}),
        call("c4", "repro_stage", {"stage": "setup"}),
        call("c5", "repro_stage", {"stage": "smoke"}),
        call("c6", "run_and_verify", {"argv": [py, "train.py"], "expect": {"regex": "accuracy", "metrics": ["accuracy"]},
                                      "env_refs": {"HF_TOKEN": "cred:q_tok"}}),
        call("c7", "repro_stage", {"stage": "experiment"}),
        call("c8", "run_and_verify", {"argv": experiment,
                                      "expect": {"exit_code": 0}, "env_refs": {"HF_TOKEN": "cred:q_tok"}}),
        call("c9", "compare_results", {"rows": [{"metric": "accuracy", "paper": 0.9}]}),
        call("c10", "fix_log", {"kind": "fact", "change": "实验室服务器 gpu01 用 ssh 登录"}),
        call("c11", "repro_report", {"verdict": "reproduced", "summary": "跑通，数值在容差内"}),
        ProviderReply("已复现。"),
    ])

    async def scenario():
        from mo_api.repro.credentials import get_credentials

        get_credentials()._kr = None
        s = ReproService()
        run = await s.create("local:demo", provider=provider, store=SessionStore(tmp_path / "s", fsync=False),
            verification_target={"kind": "readme_example", "description": "demo accuracy", "argv": experiment,
                "source_ref": "README.md", "source_files": ["README.md", "train.py"],
                "env_refs": {"HF_TOKEN": "cred:q_tok"},
                "metrics": [{"name": "accuracy", "value": 0.9, "tolerance": 0.02}]})
        await asyncio.wait_for(run.task, 10)
        assert run.status == "needs_user" and len(run.pending_questions()) == 2
        msgs_before = len(run.session.messages)
        await s.answer(run.id, {"q_exp": "main", "q_tok": "hf_SECRET123"})
        await asyncio.wait_for(run.task, 20)
        return run, msgs_before

    run, before = asyncio.run(scenario())
    assert run.status == "done" and run.verdict == "reproduced", (run.status, run.error, run.timeline[-3:])
    assert run.rounds == 2 and run.question_rounds == 1
    # append-only: round 2 starts with the answers as a user message right after round 1's history
    answer_msg = run.session.messages[before]
    assert answer_msg.role == "user" and "主实验" in answer_msg.content and "hf_SECRET123" not in answer_msg.content
    assert all("hf_SECRET123" not in json.dumps(m.to_json(), ensure_ascii=False) for m in run.session.messages)
    assert run.steps[1]["tail"].count("***") >= 1  # secret value injected but redacted
    assert run.comparison["rows"][0]["ours"] == 0.91 and run.comparison["rows"][0]["within_tol"] is True
    assert run.verification["target_verified"] is True
    assert run.comparison["rows"][0]["observation_id"]
    for step in run.steps:
        for ref in step.get("logs", {}).values():
            assert "hf_SECRET123" not in (run.workspace / ref["path"]).read_text(encoding="utf-8")
    report = (run.workspace / ".mo" / "report.md").read_text(encoding="utf-8")
    assert "示例已验证" in report
    assert "| 参考值 | 实测值 |" in report
    assert "gpu01" in (run.workspace / ".mo" / "facts.md").read_text(encoding="utf-8")
    # one system prompt + one frozen tool array for every request (stable cache prefix)
    sys0 = provider.requests[0]["messages"][0]
    tools0 = json.dumps(provider.requests[0]["tools"], sort_keys=True)
    for r in provider.requests:
        assert r["messages"][0] == sys0 and json.dumps(r["tools"], sort_keys=True) == tools0
    # skills arrive as tool results, never in the system prompt
    assert "skill: readme-to-plan" not in sys0["content"]
    assert any("skill: readme-to-plan" in (m.content or "") for m in run.session.messages if m.role == "tool")


def test_unbacked_success_is_downgraded(env, tmp_path):
    provider = ScriptedProvider([
        call("c1", "repro_stage", {"stage": "plan"}),
        call("c2", "repro_report", {"verdict": "reproduced", "summary": "应该能跑"}),
        ProviderReply("成功复现，所有指标已达标。"),
    ])

    async def scenario():
        run = await ReproService().create("local:demo", provider=provider,
                                          store=SessionStore(tmp_path / "s", fsync=False))
        await asyncio.wait_for(run.task, 10)
        return run

    run = asyncio.run(scenario())
    assert run.status == "done" and run.verdict == "not_reproduced"
    assert "降级" in run.report_md
    assert "成功复现，所有指标已达标" not in (run.last_text or "")
    assert "成功复现，所有指标已达标" not in json.dumps(run.timeline, ensure_ascii=False)


@pytest.mark.parametrize("target", [
    {},
    {"kind": "readme_example", "description": "demo", "cmd": "python train.py", "source_ref": "README.md",
     "source_files": ["train.py"]},
])
def test_invalid_target_is_rejected_before_preparation(env, target):
    with pytest.raises(ReproError) as caught:
        asyncio.run(ReproService().create("local:demo", verification_target=target, provider=ScriptedProvider([])))
    assert caught.value.code == "BAD_VERIFICATION_TARGET"


def test_missing_target_source_stops_before_model(env, tmp_path):
    provider = ScriptedProvider([])
    async def scenario():
        run = await ReproService().create("local:demo", provider=provider, store=SessionStore(tmp_path / "s"),
            verification_target={"kind": "test_suite", "description": "missing", "argv": ["python", "train.py"],
                "source_ref": "README.md", "source_files": ["missing.py"], "stdout_regex": "passed"})
        await run.task
        return run
    run = asyncio.run(scenario())
    assert run.status == "failed" and "TARGET_SOURCE_UNAVAILABLE" in run.error
    assert not provider.requests


def test_cancel_and_continue(env, tmp_path):
    gate = asyncio.Event()

    async def slow(_messages):
        await gate.wait()
        return ProviderReply("x")

    provider = ScriptedProvider([slow, ProviderReply("好的，我继续。")])

    async def scenario():
        s = ReproService()
        run = await s.create("local:demo", provider=provider, store=SessionStore(tmp_path / "s", fsync=False))
        for _ in range(200):
            if run.status == "running":
                break
            await asyncio.sleep(0.01)
        assert s.cancel(run.id)
        await asyncio.wait_for(run.task, 5)
        assert run.status == "cancelled"
        await s.continue_(run.id, "换个思路")
        await asyncio.wait_for(run.task, 5)
        return run

    run = asyncio.run(scenario())
    assert run.rounds == 2 and run.status == "needs_user"


def test_repeat_guard_refuses_third_identical_read():
    import asyncio

    from pydantic import BaseModel

    from mo_api.kernel.tools.schema import ToolError, ToolSpec
    from mo_api.repro.service import ReproRun, _guard_repeats

    class A(BaseModel):
        q: str

    async def h(ctx, a):
        return {"ok": a.q}

    run = ReproRun.__new__(ReproRun)
    run._repeat = {}
    g = _guard_repeats(ToolSpec("grep", "d", A, h), run)
    w = _guard_repeats(ToolSpec("write", "d", A, h), run)
    asyncio.run(g.handler(None, A(q="x")))
    asyncio.run(g.handler(None, A(q="x")))
    import pytest
    with pytest.raises(ToolError):
        asyncio.run(g.handler(None, A(q="x")))
    asyncio.run(w.handler(None, A(q="y")))  # a write resets
    asyncio.run(g.handler(None, A(q="x")))


def test_repeat_guard_stops_identical_failing_runs():
    import asyncio

    import pytest
    from pydantic import BaseModel

    from mo_api.kernel.tools.schema import ToolError, ToolSpec
    from mo_api.repro.service import ReproRun, _guard_repeats

    class A(BaseModel):
        cmd: str

    async def h(ctx, a):
        return {"verified": a.cmd == "good"}

    run = ReproRun.__new__(ReproRun)
    run._repeat = {}
    rv = _guard_repeats(ToolSpec("run_and_verify", "d", A, h), run)
    asyncio.run(rv.handler(None, A(cmd="bad")))
    asyncio.run(rv.handler(None, A(cmd="bad")))
    with pytest.raises(ToolError):
        asyncio.run(rv.handler(None, A(cmd="bad")))
    for _ in range(3):
        asyncio.run(rv.handler(None, A(cmd="good")))  # successful reruns are fine


def test_repeated_refusals_end_the_round():
    from mo_api.kernel.control import TurnControl
    from mo_api.repro.service import ReproRun, _refused

    run = ReproRun.__new__(ReproRun)
    run.control = TurnControl()
    for _ in range(3):
        _refused(run)
    assert run.control.token.reason is None
    _refused(run)
    assert run.control.token.reason == "doom_loop"


def test_remembered_answer_becomes_project_fact(tmp_path, monkeypatch):
    from sqlmodel import SQLModel, create_engine

    from mo_api.memory import service as ms
    from mo_api.repro.service import ReproRun
    from mo_api.storage import repro_memory_tables as t

    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    SQLModel.metadata.create_all(engine, tables=[t.MemoryItemTable.__table__, t.MemoryAuditTable.__table__])
    monkeypatch.setattr(ms, "_SERVICE", ms.MemoryService(engine, tmp_path / "s.json"))
    run = ReproRun.__new__(ReproRun)
    run.id, run.project_id, run.workspace = "r1", "p1", tmp_path
    run._remember({"scope": "project", "project_id": "p1", "content": "数据在 data/cora"})
    run._remember({"scope": "project", "project_id": "p1", "content": "数据在 data/cora"})  # dedupe
    items = ms.get_memory_service().list()
    assert [(i["scope"], i["scope_id"], i["kind"], i["source_ref"]) for i in items] == \
        [("project", "p1", "fact", "repro_run:r1")]
    assert [a["actor"] for a in ms.get_memory_service().audit(items[0]["id"])] == ["user"]
    assert "data/cora" in (tmp_path / ".mo" / "facts.md").read_text(encoding="utf-8")


def test_repeat_guard_counts_raised_failures_and_ignores_rewording():
    """Windows 11 pygcn: `uv venv .venv -p 3.11` failed 10x. The sandbox raised (not returned) and
    the model reworded `purpose`, so the old guard (args-JSON key, returned payloads only) never fired."""
    import asyncio

    import pytest
    from pydantic import BaseModel

    from mo_api.kernel.tools.schema import ToolError, ToolSpec
    from mo_api.repro.service import ReproRun, _guard_repeats

    class A(BaseModel):
        cmd: str
        cwd: str = "."
        purpose: str = ""

    calls = []

    async def h(ctx, a):
        calls.append(a.cmd)
        raise ToolError("SANDBOX_RUNNER_FAILED", "error: Failed to create temp dir: Access is denied. (os error 5)")

    run = ReproRun.__new__(ReproRun)
    run._repeat = {}
    rv = _guard_repeats(ToolSpec("run_and_verify", "d", A, h), run)
    for purpose, cwd in (("create venv with python 3.11", "."), ("create venv", "./")):
        with pytest.raises(ToolError) as e:
            asyncio.run(rv.handler(None, A(cmd="uv venv .venv  -p 3.11", cwd=cwd, purpose=purpose)))
        assert e.value.code == "SANDBOX_RUNNER_FAILED"
    with pytest.raises(ToolError) as e:
        asyncio.run(rv.handler(None, A(cmd="uv venv .venv -p 3.11", purpose="again")))
    assert e.value.code == "REPEATED_CALL" and "Access is denied" in e.value.message
    assert "python -m venv" in e.value.resolution
    assert len(calls) == 2  # the 3rd never ran


def test_repeat_guard_does_not_count_scale_card_refusals():
    import asyncio

    import pytest
    from pydantic import BaseModel

    from mo_api.kernel.tools.schema import ToolError, ToolSpec
    from mo_api.repro.service import ReproRun, _guard_repeats

    class A(BaseModel):
        cmd: str

    async def h(ctx, a):
        raise ToolError("ASK_SCALE_FIRST", "long")

    run = ReproRun.__new__(ReproRun)
    run._repeat = {}
    rv = _guard_repeats(ToolSpec("run_and_verify", "d", A, h), run)
    for _ in range(4):
        with pytest.raises(ToolError) as e:
            asyncio.run(rv.handler(None, A(cmd="python train.py")))
        assert e.value.code == "ASK_SCALE_FIRST"


def test_background_regex_catches_powershell_jobs_not_call_operator():
    from mo_api.repro.tools import _BACKGROUND

    assert _BACKGROUND.search("Start-Process python -ArgumentList train.py")
    assert _BACKGROUND.search("start-job { python train.py }")
    assert not _BACKGROUND.search("& .venv\\Scripts\\python.exe train.py")
    assert not _BACKGROUND.search("python train.py 2>&1 | Tee-Object log.txt")


def test_repeat_guard_counts_crashes_too():
    import asyncio

    import pytest
    from pydantic import BaseModel

    from mo_api.kernel.tools.schema import ToolError, ToolSpec
    from mo_api.repro.service import ReproRun, _guard_repeats

    class A(BaseModel):
        cmd: str
        timeout_s: float = 60

    async def h(ctx, a):
        raise NotImplementedError()

    run = ReproRun.__new__(ReproRun)
    run._repeat = {}
    rv = _guard_repeats(ToolSpec("run_and_verify", "d", A, h), run)
    for t in (60, 600):
        with pytest.raises(NotImplementedError):
            asyncio.run(rv.handler(None, A(cmd="dir", timeout_s=t)))
    with pytest.raises(ToolError) as e:
        asyncio.run(rv.handler(None, A(cmd="dir")))
    assert e.value.code == "REPEATED_CALL" and "NotImplementedError" in e.value.message


def test_short_circuited_command_calls_are_counted_recorded_and_refused():
    """Kernel INFRA_BROKEN short-circuit -> repro guard still counts, records a failed step per
    call, and the 3rd identical call becomes REPEATED_CALL quoting the original error."""
    from pydantic import BaseModel

    from mo_api.kernel.tools.schema import ToolSpec
    from mo_api.repro.service import ReproRun, _guard_repeats

    class A(BaseModel):
        cmd: str
        cwd: str = "."
        purpose: str = ""

    async def h(ctx, a):
        raise AssertionError("handler must not run")

    run = ReproRun("r", "p", "t", "u", None, "", __import__("pathlib").Path("."))
    run._db_step = lambda step: None
    rv = _guard_repeats(ToolSpec("run_and_verify", "d", A, h, effect="exec"), run)
    infra = {"ok": False, "error": {"code": "INFRA_BROKEN", "message": "(SANDBOX_RUNNER_FAILED: cannot label X)"}}
    out = [rv.skipped(None, A(cmd="uv venv .venv -p 3.99"), infra) for _ in range(3)]
    assert out[0] is None and out[1] is None
    assert out[2]["error"]["code"] == "REPEATED_CALL" and "cannot label X" in out[2]["error"]["message"]
    assert len(run.steps) == 3 and all(s["status"] == "failed" for s in run.steps)
    assert run.steps[0]["outcome"] == "INFRA_BROKEN" and "cannot label X" in run.steps[0]["tail"]
    assert run.steps[2]["outcome"] == "REPEATED_CALL"


def test_bash_runner_failure_is_recorded_as_failed_step():
    import pytest
    from pydantic import BaseModel

    from mo_api.kernel.tools.schema import ToolError, ToolSpec
    from mo_api.repro.service import ReproRun, _guard_repeats

    class B(BaseModel):
        command: str

    async def h(ctx, a):
        raise ToolError("SANDBOX_RUNNER_FAILED", "mo-lowbox: cannot label W low-integrity")

    run = ReproRun("r", "p", "t", "u", None, "", __import__("pathlib").Path("."))
    run._db_step = lambda step: None
    b = _guard_repeats(ToolSpec("bash", "d", B, h, effect="exec"), run)
    for _ in range(2):
        with pytest.raises(ToolError):
            asyncio.run(b.handler(None, B(command="ls")))
    with pytest.raises(ToolError) as e:
        asyncio.run(b.handler(None, B(command="ls")))
    assert e.value.code == "REPEATED_CALL" and "cannot label W" in e.value.message
    assert [s["kind"] for s in run.steps] == ["bash"] * 3
    assert run.steps[0]["outcome"] == "SANDBOX_RUNNER_FAILED" and run.steps[0]["status"] == "failed"
