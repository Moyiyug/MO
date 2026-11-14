"""Recovery creates an approval draft even when an old process cannot be accounted for."""

import asyncio
import subprocess
import sys

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlmodel import Session

from mo_api.repro import persistence, routes, service
from mo_api.storage.repro_memory_tables import ReproCheckpointTable


async def test_newer_execution_policy_remains_read_only_after_restart(tmp_path, engine, monkeypatch):
    root = tmp_path / "workspaces"
    root.mkdir()
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "README.md").write_text("# experiment", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    current = service.ReproService()
    preview = current.sources().preview(source_dir)
    source = current.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    run = await current.create_planned(source["source_id"])
    version, plan_hash = run.plan["version"], run.plan["hash"]
    current.approve(run.id, version, plan_hash)
    with Session(engine) as db:
        checkpoint = db.get(ReproCheckpointTable, run.id)
        assert checkpoint.snapshot["_execution_policy"]["schema_version"] == 1
        original = {**checkpoint.snapshot, "_execution_policy": {"schema_version": 99, "future_grant": True}}
        checkpoint.snapshot = original
        db.add(checkpoint)
        db.commit()

    restarted = service.ReproService()
    monkeypatch.setattr(routes, "get_repro_service", lambda: restarted)
    app = FastAPI()
    app.include_router(routes.router)
    url = f"/repro/runs/{run.id}"
    binding = {"plan_version": version, "plan_hash": plan_hash}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        detail = (await client.get(url)).json()
        assert detail["readonly"] is True and detail["can_recover"] is False
        assert detail["error_code"] == "EXECUTION_POLICY_UNSUPPORTED"
        assert "需要兼容版本恢复" in detail["error"]
        for suffix in ("/plan/approve", "/execute", "/recover", "/plan/revise-environment", "/continue", "/answers"):
            response = await client.post(url + suffix, json=binding)
            assert response.status_code == 409 and response.json()["error"] == "EXECUTION_POLICY_UNSUPPORTED", suffix
    with Session(engine) as db:
        assert db.get(ReproCheckpointTable, run.id).snapshot == original
    assert not run.workspace.exists() and not restarted.runs


@pytest.mark.parametrize("source_changed", [False, True])
async def test_restart_recovery_fences_expired_attempt_and_keeps_history(tmp_path, engine, monkeypatch, source_changed):
    root = tmp_path / "workspaces"
    root.mkdir()
    original = tmp_path / "source"
    original.mkdir()
    (original / "README.md").write_text("# local test", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    first = service.ReproService()
    preview = first.sources().preview(original)
    source = first.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    run = await first.create_planned(source["source_id"])
    plan_hash = run.plan["hash"]
    first.approve(run.id, 1, plan_hash)
    assert persistence.transition(run.id, "approved", "running", plan_hash, owner="prior", boundary="tools_started")
    first.sources().copy_to(source["source_id"], run.workspace)
    marker = run.workspace / "prior-evidence.txt"
    marker.write_text("already ran", encoding="utf-8")
    fresh = service.ReproService()
    monkeypatch.setattr(routes, "get_repro_service", lambda: fresh)
    calls = []

    async def record_execute(new_run, **_):
        calls.append(new_run.id)

    monkeypatch.setattr(service.ReproService, "_execute_approved", staticmethod(record_execute))
    app = FastAPI()
    app.include_router(routes.router)
    url = f"/repro/runs/{run.id}"
    binding = {"plan_version": 1, "plan_hash": plan_hash}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(url + "/recover", json=binding)).status_code == 409
        with Session(engine) as db:
            checkpoint = db.get(ReproCheckpointTable, run.id)
            checkpoint.heartbeat = 1
            checkpoint.snapshot = {**checkpoint.snapshot, "active_s": 7, "timer_running": True}
            db.add(checkpoint)
            db.commit()
            before = checkpoint.snapshot
        detail = (await client.get(url)).json()
        assert detail["status"] == "interrupted" and detail["timer_running"] is False and detail["active_s"] == 7
        assert not persistence.heartbeat(run.id, "prior")
        with Session(engine) as db:
            assert db.get(ReproCheckpointTable, run.id).snapshot == before
        assert (await client.post(url + "/recover", json={**binding, "plan_hash": "f" * 64})).status_code == 409
        assert (await client.post(url + "/continue", json={"text": ""})).status_code == 409
        if source_changed:
            store = fresh.sources()
            get_source = store.get
            monkeypatch.setattr(store, "get", lambda key: {**get_source(key), "manifest_hash": "changed"})
            response = await client.post(url + "/recover", json=binding)
            assert response.status_code == 409 and response.json()["error"] == "SOURCE_CHANGED"
            assert not calls and marker.read_text(encoding="utf-8") == "already ran"
            return
        left, right = await asyncio.gather(*(client.post(url + "/recover", json=binding) for _ in range(2)))
        assert left.status_code == right.status_code == 200, (left.text, right.text)
        candidate = left.json()
        assert candidate["id"] == right.json()["id"]
        assert candidate["status"] == "awaiting_approval"
        assert candidate["plan"]["previous_run_id"] == run.id
        assert candidate["plan"]["recovery"]["workspace_reused"] is False
        assert not fresh.runs[candidate["id"]].workspace.exists()
        assert not calls and marker.read_text(encoding="utf-8") == "already ran"
        candidate_url = f"/repro/runs/{candidate['id']}"
        new_binding = {"plan_version": 2, "plan_hash": candidate["plan"]["hash"]}
        assert (await client.post(candidate_url + "/plan/approve", json=new_binding)).status_code == 200
        assert not calls
        assert (await client.post(url + "/cancel", json={})).status_code == 409
        assert (await client.post(candidate_url + "/execute", json=binding)).status_code == 409


async def test_interrupted_research_attempt_keeps_its_plan_and_budget(client, tmp_path, engine, monkeypatch):
    from mo_api.repro.research_execution import ATTEMPT_SECONDS
    from mo_api.services import research_experiments

    root = tmp_path / "workspaces"
    root.mkdir()
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    repro = service.ReproService()
    monkeypatch.setattr(research_experiments, "get_repro_service", lambda: repro)

    proposal = await client.post("/api/proposals", json={"mode": "discussion", "seed": "研究偏态区间的覆盖率"})
    assert proposal.status_code == 201, proposal.text
    experiments = f"/api/proposals/{proposal.json()['conversation_id']}/experiments"
    study = await client.post(experiments, json={"example": "coverage", "request_id": "recovery-check"})
    assert study.status_code == 200, study.text
    url = f"{experiments}/{study.json()['id']}"

    prepared = await client.post(url + "/prepare", json={"revision": 1})
    assert prepared.status_code == 200, prepared.text
    prior, = prepared.json()["versions"][0]["runs"]
    binding = {"revision": 1, "run_id": prior["id"], "plan_version": prior["plan_version"], "plan_hash": prior["plan_hash"]}
    assert (await client.post(url + "/approve", json=binding)).status_code == 200
    previous_run = repro.runs[prior["id"]]
    assert persistence.transition(previous_run.id, "approved", "running", binding["plan_hash"], owner="prior",
                                  boundary="tools_started", research_plan=previous_run.plan)
    repro.sources().copy_to(previous_run.plan["source_id"], previous_run.workspace)
    prior_evidence = previous_run.workspace / "prior-evidence.txt"
    prior_evidence.write_text("partial output retained", encoding="utf-8")
    with Session(engine) as db:
        checkpoint = db.get(ReproCheckpointTable, previous_run.id)
        checkpoint.heartbeat = 1
        db.add(checkpoint)
        db.commit()

    repro = service.ReproService()
    attempted = []

    async def record_start(run, **_):
        attempted.append(run.id)

    monkeypatch.setattr(repro, "_execute_approved", record_start)
    current = (await client.get(experiments)).json()
    assert current["experiments"][0]["versions"][0]["runs"][0]["status"] == "interrupted"
    assert (current["budget"]["attempts"], current["budget"]["seconds"]) == (1, ATTEMPT_SECONDS)

    recovery = await client.post(url + "/recover", json=binding)
    assert recovery.status_code == 200, recovery.text
    old_attempt, candidate = recovery.json()["versions"][0]["runs"]
    assert old_attempt["status"] == "interrupted"
    assert candidate["status"] == "awaiting_approval" and candidate["plan_version"] == 2
    assert candidate["previous_run_id"] == previous_run.id
    candidate_run = repro.runs[candidate["id"]]
    assert candidate_run.plan["research_study"] == previous_run.plan["research_study"]
    assert candidate_run.plan["target_source_hashes"] == previous_run.plan["target_source_hashes"]
    assert candidate_run.workspace != previous_run.workspace and not candidate_run.workspace.exists()
    assert prior_evidence.read_text(encoding="utf-8") == "partial output retained"
    retry = await client.post(url + "/recover", json=binding)
    assert retry.status_code == 200 and [run["id"] for run in retry.json()["versions"][0]["runs"]] == [previous_run.id, candidate_run.id]
    new_binding = {**binding, "run_id": candidate["id"], "plan_version": candidate["plan_version"], "plan_hash": candidate["plan_hash"]}
    assert (await client.post(url + "/start", json=new_binding)).status_code == 409
    assert (await client.post(url + "/approve", json=new_binding)).status_code == 200
    approved = (await client.get(experiments)).json()
    assert (approved["budget"]["attempts"], approved["budget"]["seconds"]) == (1, ATTEMPT_SECONDS) and not attempted
    assert (await client.post(url + "/start", json=new_binding)).status_code == 200
    await candidate_run.task
    assert attempted == [candidate_run.id]
    restarted = (await client.get(experiments)).json()
    assert (restarted["budget"]["attempts"], restarted["budget"]["seconds"]) == (2, 2 * ATTEMPT_SECONDS)


@pytest.mark.parametrize("scenario", ["prepared", "occupied", "partial", "verified", "stale-proof", "live-revision"])
async def test_recovery_after_restart_checks_workspace_before_reuse(tmp_path, engine, monkeypatch, scenario):
    from mo_api.repro.environment import inspect_workspace_environment
    from mo_api.repro.recovery import record_dependency_probe
    from mo_api.repro.recovery_dependencies import prepare_dependency_probe, verified_versions
    from mo_api.repro.verification import save_logs

    root = tmp_path / "workspaces"
    root.mkdir()
    original = tmp_path / "source"
    original.mkdir()
    (original / "README.md").write_text("# local test", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    first = service.ReproService()
    preview = first.sources().preview(original)
    source = first.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    run = await first.create_planned(source["source_id"])
    binding = run.plan["version"], run.plan["hash"]
    first.approve(run.id, *binding)
    if scenario == "occupied":
        run.workspace.mkdir()
        (run.workspace / "unrelated.txt").write_text("owned by another process", encoding="utf-8")
        run.status, run.error_code = "failed", "SOURCE_DESTINATION_EXISTS"
    else:
        first.sources().copy_to(source["source_id"], run.workspace)
        subprocess.run([sys.executable, "-m", "venv", "--copies", "--without-pip", str(run.workspace / ".venv")],
                       check=True, timeout=30)
        run.status = "cancelled"
    if scenario in {"partial", "verified", "stale-proof", "live-revision"}:
        run.recovery_attempts = [{"plan_hash": binding[1], "step_id": "install", "fingerprint": "test-install",
                                  "status": "cancelled" if scenario == "partial" else "failed"}]
        config = run.workspace / ".venv" / "pyvenv.cfg"
        original_config = config.read_bytes()
    if scenario in {"verified", "stale-proof"}:
        reviewed = inspect_workspace_environment(first.sources(), run.workspace,
                                                 host_python=run.preflight["python"])
        probe = prepare_dependency_probe(run, ["uv", "pip", "install", "demo==2"], ".", reviewed, [])
        output = 'MO_DEPENDENCY_PROBE_V1 {"demo":"2.0"}'
        logs = save_logs(run.workspace, "probe", {"stdout": output})
        run.recovery_state = {"step_id": "install" if scenario == "verified" else "earlier-install"}
        record_dependency_probe(run, probe, "probe", logs, verified_versions(probe, output))
    if scenario == "live-revision":
        run.status = "needs_user"
        run.task = asyncio.create_task(asyncio.sleep(0))
        await run.task
        run._db_run()
        with pytest.raises(service.ReproError) as refused:
            await first.revise_environment(run.id, *binding)
        assert refused.value.code == "WORKSPACE_DEPENDENCIES_UNVERIFIED"
    run._db_run()
    fresh = service.ReproService()
    candidate = await fresh.recover(run.id, *binding)
    assert candidate.status == "awaiting_approval"
    reused = scenario in {"prepared", "verified"}
    assert (candidate.workspace == run.workspace) is reused
    assert bool(candidate.plan["environment"].get("workspace_venv")) is reused
    assert candidate.plan["recovery"]["workspace_reused"] is reused
    if scenario == "occupied":
        assert (run.workspace / "unrelated.txt").read_text(encoding="utf-8") == "owned by another process"
    if scenario in {"partial", "stale-proof", "live-revision"}:
        assert "依赖核验" in candidate.plan["recovery"]["reason"]
        assert config.read_bytes() == original_config
        assert not candidate.workspace.exists()
        assert not candidate.plan["environment"].get("dependency_verification")
    if scenario == "verified":
        assert candidate.plan["environment"]["dependency_verification"]["versions"] == {"demo": "2.0"}
    assert candidate.plan["previous_run_id"] == run.id and candidate.plan["hash"] != binding[1]
    assert candidate.task is None and candidate.session is None


async def test_cancel_waits_for_child_tree_and_preserves_log(tmp_path, engine, monkeypatch):
    psutil = pytest.importorskip("psutil")

    from mo_api.kernel.messages import ProviderReply, ToolCall
    from mo_api.kernel.provider import ScriptedProvider
    from mo_api.kernel.sandbox.seam import ConfinedArgv, SandboxProvider
    from mo_api.kernel.session.store import SessionStore

    class FixtureBackend:
        name = "fixture"

        def available(self):
            return True

        def confine(self, argv, policy):
            return ConfinedArgv(list(argv), "partial", ())

    root = tmp_path / "workspaces"
    root.mkdir()
    original = tmp_path / "source"
    original.mkdir()
    (original / "README.md").write_text("# Run cancellation test\n", encoding="utf-8")
    (original / "worker.py").write_text(
        "import os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "print('test process started', flush=True)\n"
        "Path('.mo/ready').write_text(f'{os.getpid()} {child.pid}')\n"
        "time.sleep(30)\n", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.kernel.permissions.setup.default_provider", lambda: SandboxProvider([FixtureBackend()]))
    svc = service.ReproService()
    preview = svc.sources().preview(original)
    source = svc.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    run = await svc.create_planned(source["source_id"], verification_target={
        "kind": "test_suite", "description": "验证取消", "source_ref": "README.md",
        "source_files": ["README.md", "worker.py"], "argv": ["python", "worker.py"],
        "stdout_regex": "^test process started$",
    })
    binding = run.plan["version"], run.plan["hash"]
    svc.approve(run.id, *binding)

    def reply(name, tool, args):
        return ProviderReply(None, tool_calls=(ToolCall(name, tool, args),))

    provider = ScriptedProvider([
        reply("probe", "repro_stage", {"stage": "probe"}),
        reply("setup", "repro_stage", {"stage": "setup"}),
        reply("target", "run_and_verify", {"argv": run.plan["target"]["argv"], "timeout_s": 30}),
    ])
    await svc.execute(run.id, *binding, provider=provider, store=SessionStore(tmp_path / "sessions"))
    ready = run.workspace / ".mo" / "ready"
    async with asyncio.timeout(10):
        while not ready.exists() or not ready.stat().st_size:
            if run.task.done():
                pytest.fail(f"process did not start: {run.timeline}")
            await asyncio.sleep(0.02)
    processes = [psutil.Process(int(pid)) for pid in ready.read_text().split()]
    assert len(processes) == 2 and all(process.is_running() for process in processes)
    app = FastAPI()
    app.include_router(routes.router)
    monkeypatch.setattr(routes, "get_repro_service", lambda: svc)
    prefix = f"/repro/runs/{run.id}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        recovery, cancel = await asyncio.gather(
            client.post(prefix + "/recover", json={"plan_version": binding[0], "plan_hash": binding[1]}),
            client.post(prefix + "/cancel", json={}),
        )
        assert recovery.status_code == 409 and cancel.status_code == 200
    await asyncio.wait_for(run.task, 5)
    assert all(not process.is_running() or process.status() == psutil.STATUS_ZOMBIE for process in processes)
    assert run.status == "cancelled" and run.to_dict()["timer_running"] is False
    step = run.steps[-1]
    assert step["outcome"] == "cancelled" and step["status"] == "failed"
    assert step["started"] <= step["last_output_at"] <= step["finished"]
    output = persistence.read_verified_log(run.workspace, step["id"], "stdout", step["logs"]["stdout"], 4096)
    assert b"test process started" in output
