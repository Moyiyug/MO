"""Exercise durable approval, execution claims and read-only history through the HTTP surface."""
import asyncio
import hashlib
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from mo_api.repro import routes, service


@pytest.mark.asyncio
async def test_minimum_validation_requires_review_before_execution(tmp_path, engine, monkeypatch):
    from mo_api.repro import probe

    root = tmp_path / "workspaces"
    root.mkdir()
    original = tmp_path / "source"
    original.mkdir()
    readme = original / "README.md"
    readme.write_text("# Demo\n```python\nfrom demo import score\nprint(score) # prints 42\n```\n", encoding="utf-8")
    (original / "demo.py").write_text("score = 42\n", encoding="utf-8")
    python = {"path": "python", "canonical_path": "python", "sha256": "a" * 64, "version": "3.13.9"}
    monkeypatch.setattr(probe, "probe", lambda *_: {"python": [python], "os": {"system": "linux"}})
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    svc = service.ReproService()
    monkeypatch.setattr(routes, "get_repro_service", lambda: svc)
    app = FastAPI()
    app.include_router(routes.router)
    calls = []

    async def execute(run, **kwargs):
        calls.append(run.id)

    monkeypatch.setattr(svc, "_execute_approved", execute)

    def import_snapshot():
        preview = svc.sources().preview(original)
        return svc.sources().import_source(preview["preview_id"], preview["manifest_hash"])["source_id"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        created = await client.post("/repro/runs", json={"source_id": import_snapshot(), "propose_minimum": True})
        assert created.status_code == 200, created.text
        run = created.json()
        plan = run["plan"]
        assert run["status"] == "awaiting_approval"
        assert plan["minimum_validation"]["expected_output"] == ["42"]
        assert set(plan["target_source_hashes"]) == {"README.md", "demo.py"}
        assert plan["authorization"]["approved_command"]["argv"] == plan["target"]["argv"]
        endpoint = f"/repro/runs/{run['id']}"
        binding = {"plan_version": plan["version"], "plan_hash": plan["hash"]}
        assert (await client.post(endpoint + "/execute", json=binding)).status_code == 409
        assert (await client.post(endpoint + "/plan/approve", json=binding)).status_code == 200
        assert not calls
        assert (await client.post(endpoint + "/execute", json=binding)).status_code == 200
        await asyncio.sleep(0)
        assert calls == [run["id"]]

        readme.write_text("# No documented result\n", encoding="utf-8")
        created = await client.post("/repro/runs", json={"source_id": import_snapshot(), "propose_minimum": True})
        assert created.status_code == 200, created.text
        run = created.json()
        assert run["plan"]["minimum_validation"]["status"] == "needs_input"
        assert run["plan"]["target"] is None
        assert "approve_plan" not in run["allowed_actions"]
        response = await client.post(f"/repro/runs/{run['id']}/plan/approve", json={
            "plan_version": run["plan"]["version"], "plan_hash": run["plan"]["hash"],
        })
        assert response.status_code == 409 and response.json()["error"] == "PLAN_BLOCKED"


@pytest.mark.asyncio
async def test_run_list_redacts_diagnostics_and_preserves_plan_bindings(tmp_path, monkeypatch):
    from mo_api.kernel import runs, workspace_root

    unsafe = r"Read D:\private-fixture\source.py with token=fixture_token"
    run = service.ReproRun("run", "project", "Example", "", None, "", tmp_path,
                           status="needs_user", question_rounds=1)
    run.error = run.last_text = unsafe
    run.plan = {"hash": "plan-binding", "target": {"argv": [r"D:\approved\python.exe", "verify.py"]}}
    run.questions = [{"id": "q", "question": "Choose a source", "why": unsafe, "round": 1, "answer": None,
                      "options": [{"label": unsafe, "value": "opaque-answer"}]}]
    summary = run.to_dict()
    rows = [summary, {**summary, "id": "previous", "readonly": True}]
    monkeypatch.setattr(routes, "get_repro_service", lambda: SimpleNamespace(list=lambda: rows))
    monkeypatch.setattr(runs, "workspace_root", lambda: None)
    monkeypatch.setattr(workspace_root, "resolve", lambda: workspace_root.RootInfo(None, None, False, None))
    app = FastAPI()
    app.include_router(routes.router)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/repro/runs")

    assert response.status_code == 200
    assert "private-fixture" not in response.text and "fixture_token" not in response.text
    for row in response.json()["items"]:
        assert row["plan"] == run.plan
        assert row["pending_questions"][0]["options"][0]["value"] == "opaque-answer"
    assert summary["error"] == run.questions[0]["why"] == unsafe


@pytest.mark.asyncio
async def test_browser_log_redacts_verified_bytes_without_moving_observation_lines(tmp_path, monkeypatch):
    run = service.ReproRun("run", "project", "Example", "", None, "", tmp_path)
    step_id = "a" * 12
    path = f".mo/evidence/{step_id}.stdout.txt"
    evidence = tmp_path / path
    evidence.parent.mkdir(parents=True)
    original = (
        'begin\r\nTraceback (most recent call last):\r\n  File "D:\\private-fixture\\worker.py", line 7\r\n'
        "RuntimeError: private stack detail\r\n-----BEGIN PRIVATE KEY-----\r\nfixture_key_bytes\r\n"
        "-----END PRIVATE KEY-----\r\nAuthorization: Bearer\r\nfixture_folded_token\r\nrecall=0.93\r\n"
    ).encode()
    evidence.write_bytes(original)
    source_hash = hashlib.sha256(original).hexdigest()
    ref = {"path": path, "sha256": source_hash}
    run.steps = [{"id": step_id, "logs": {"stdout": ref}}]
    monkeypatch.setattr(routes, "get_repro_service", lambda: SimpleNamespace(get=lambda _: run))
    app = FastAPI()
    app.include_router(routes.router)
    url = f"/repro/runs/{run.id}/steps/{step_id}/logs/stdout"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(url)
        assert response.status_code == 200
        assert all(secret not in response.text for secret in (
            "private-fixture", "private stack detail", "fixture_key_bytes", "fixture_folded_token",
        ))
        assert response.text.splitlines()[9] == "recall=0.93"
        assert response.content.count(b"\r\n") == original.count(b"\r\n")
        assert response.headers["X-Repro-Evidence-SHA256"] == source_hash
        assert response.headers["X-Repro-View-SHA256"] == hashlib.sha256(response.content).hexdigest() != source_hash
        assert evidence.read_bytes() == original and ref["sha256"] == source_hash
        evidence.write_bytes(original.replace(b"0.93", b"0.99"))
        refused = await client.get(url)
        assert refused.status_code == 404
        assert "X-Repro-Evidence-SHA256" not in refused.headers


@pytest.mark.asyncio
async def test_experiment_review_is_bound_to_approved_plan(tmp_path, engine, monkeypatch):
    root = tmp_path / "workspaces"
    root.mkdir()
    original = tmp_path / "source"
    original.mkdir()
    (original / "README.md").write_text("# Dataset: 1797 samples", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    svc = service.ReproService()
    monkeypatch.setattr(routes, "get_repro_service", lambda: svc)
    preview = svc.sources().preview(original)
    imported = svc.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    app = FastAPI()
    app.include_router(routes.router)
    calls = []

    async def execute(run, **kwargs):
        calls.append(run.id)

    monkeypatch.setattr(service.ReproService, "_execute_approved", staticmethod(execute))
    design = {"objective": "比较检索方法", "total_samples": 1797, "held_out_samples": 200,
              "disjoint_query_base": True, "planned_base_sizes": [1800],
              "evidence_refs": {"total_samples": ["README.md:1"]}}
    body = {"source_id": imported["source_id"], "experiment_design": design}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/repro/runs", json={**body, "experiment_review": {}})).status_code == 422
        created = await client.post("/repro/runs", json=body)
        assert created.status_code == 200, created.text
        run = created.json()
        assert run["plan"]["experiment_review"]["status"] == "blocked"
        assert run["plan"]["experiment_review"]["source_binding"] == imported["manifest_hash"]
        old_binding = {"plan_version": run["plan"]["version"], "plan_hash": run["plan"]["hash"]}
        response = await client.post(f"/repro/runs/{run['id']}/plan/approve", json=old_binding)
        assert response.status_code == 409 and response.json()["error"] == "EXPERIMENT_DESIGN_BLOCKED"
        design["planned_base_sizes"] = [1597]
        corrected = (await client.post("/repro/runs", json=body)).json()
        endpoint = f"/repro/runs/{corrected['id']}"
        binding = {"plan_version": corrected["plan"]["version"], "plan_hash": corrected["plan"]["hash"]}
        assert binding["plan_hash"] != old_binding["plan_hash"]
        assert (await client.post(endpoint + "/plan/approve", json=binding)).status_code == 200
        assert not calls
        assert (await client.post(endpoint + "/execute", json=old_binding)).status_code == 409
        snapshot = svc.sources().root / imported["source_id"] / "content"
        (snapshot / "README.md").write_text("# Source changed", encoding="utf-8")
        refused = await client.post(endpoint + "/execute", json=binding)
        assert refused.status_code == 409 and refused.json()["error"] == "SOURCE_CHANGED"
        assert not calls


@pytest.mark.asyncio
async def test_approval_execute_and_history(tmp_path, engine, monkeypatch):
    root = tmp_path / "workspaces"
    root.mkdir()
    original = tmp_path / "中文 source"
    original.mkdir()
    (original / "README.md").write_text("# Example\n", encoding="utf-8")
    (original / "example.py").write_text("print(42)\n", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    svc = service.ReproService()
    monkeypatch.setattr(routes, "get_repro_service", lambda: svc)

    calls = []

    async def execute(run, **kwargs):
        calls.append(run.id)
        run.finish("not_reproduced", "示例测试", [], None)
        run.status = "done"
        run._db_run()

    monkeypatch.setattr(service.ReproService, "_execute_approved", staticmethod(execute))
    app = FastAPI()
    app.include_router(routes.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        preview = (await client.post("/repro/sources/preview", json={"path": str(original)})).json()
        imported = (await client.post("/repro/sources/import", json={
            "preview_id": preview["preview_id"], "manifest_hash": preview["manifest_hash"],
        })).json()
        missing_target = await client.post("/repro/runs", json={
            "source_id": imported["source_id"], "approval_mode": "reviewed_plan",
        })
        assert missing_target.status_code == 400
        assert missing_target.json()["error"] == "BAD_APPROVAL_MODE"
        created = await client.post("/repro/runs", json={
            "source_id": imported["source_id"], "approval_mode": "review_each",
        })
        assert created.status_code == 200, created.text
        run = created.json()
        assert run["status"] == "awaiting_approval" and run["preflight"]["python"]
        assert run["plan"]["authorization"]["approval_mode"] == "review_each"
        assert run["plan"]["authorization"]["approved_command"] is None
        assert not calls
        prefix = f"/repro/runs/{run['id']}"
        binding = {"plan_version": run["plan"]["version"], "plan_hash": run["plan"]["hash"]}
        assert (await client.post(prefix + "/execute", json=binding)).status_code == 409
        stale = {**binding, "plan_hash": "0" * 64}
        assert (await client.post(prefix + "/plan/approve", json=stale)).status_code == 409
        creating_service = svc
        svc = service.ReproService()
        approved = await client.post(prefix + "/plan/approve", json=binding)
        assert approved.status_code == 200 and approved.json()["status"] == "approved"
        assert not calls

        svc = creating_service
        assert (await client.get(prefix)).json()["status"] == "approved"
        outcomes = await asyncio.gather(*(client.post(prefix + "/execute", json=binding) for _ in range(2)))
        assert sorted(response.status_code for response in outcomes) == [200, 409]
        await svc.runs[run["id"]].task
        assert calls == [run["id"]]

        svc = service.ReproService()
        detail = (await client.get(prefix)).json()
        assert detail["readonly"] and detail["status"] == "done"
        assert detail["verdict"] == "not_reproduced"
        assert "示例测试" in (await client.get(prefix + "/report")).text
        assert (await client.get(prefix + "/bundle")).content.startswith(b"PK")
        assert (await client.get("/repro/runs")).json()["items"][0]["id"] == run["id"]


@pytest.mark.asyncio
async def test_restart_recovers_only_unstarted_checkpoint(tmp_path, engine, monkeypatch):
    from sqlmodel import Session
    from mo_api.storage.repro_memory_tables import ReproCheckpointTable
    from mo_api.repro import persistence

    root = tmp_path / "root"
    root.mkdir()
    original = tmp_path / "source"
    original.mkdir()
    (original / "README.md").write_text("# demo", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    svc = service.ReproService()
    preview = svc.sources().preview(original)
    source = svc.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    planned = await svc.create_planned(source["source_id"])
    binding = planned.plan["version"], planned.plan["hash"]
    svc.approve(planned.id, *binding)
    assert persistence.transition(planned.id, "approved", "preparing", binding[1], owner="lost-owner")
    with Session(engine) as session:
        row = session.get(ReproCheckpointTable, planned.id)
        row.heartbeat = 1
        session.add(row)
        session.commit()

    svc = service.ReproService()
    assert svc.get(planned.id).to_dict()["status"] == "interrupted"
    resumed = await svc.continue_(planned.id)
    assert resumed.id != planned.id and resumed.attempt == 2
    assert resumed.plan == planned.plan and resumed.status == "approved"
    assert not persistence.heartbeat(planned.id, "lost-owner", "tools_started")
    with pytest.raises(service.ReproError, match="无法确认"):
        await service.ReproService().continue_(planned.id)

    assert persistence.transition(resumed.id, "approved", "preparing", binding[1], owner="tool-owner")
    with Session(engine) as session:
        row = session.get(ReproCheckpointTable, resumed.id)
        row.checkpoint = "tools_started"
        row.heartbeat = 1
        session.add(row)
        session.commit()
    with pytest.raises(service.ReproError, match="无法确认"):
        await service.ReproService().continue_(resumed.id)


@pytest.mark.asyncio
async def test_reviewed_target_runs_through_agent_and_history_keeps_missing_evidence(tmp_path, engine, monkeypatch):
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

    def call(id_, name, arguments):
        return ProviderReply(None, tool_calls=(ToolCall(id_, name, arguments),))

    root = tmp_path / "root"
    root.mkdir()
    original = tmp_path / "中文 示例"
    original.mkdir()
    (original / "README.md").write_text("# Example\npython example.py -> 42\n", encoding="utf-8")
    fixture_secret = "sensitive-fixture-value"
    source_code = f"print(42)\nprint('recall=0.93')\nprint('HF_TOKEN={fixture_secret}')\n"
    (original / "example.py").write_text(source_code, encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.kernel.permissions.setup.default_provider",
                        lambda: SandboxProvider([FixtureBackend()]))
    svc = service.ReproService()
    preview = svc.sources().preview(original)
    imported = svc.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    with pytest.raises(service.ReproError, match="固定验收目标"):
        await svc.create_planned(imported["source_id"], approval_mode="reviewed_plan")
    run = await svc.create_planned(imported["source_id"], approval_mode="reviewed_plan", verification_target={
        "kind": "readme_example", "description": "输出 42", "source_ref": "README.md:2",
        "source_files": ["README.md", "example.py"], "argv": ["python", "example.py"],
        "stdout_regex": "^42$",
        "metrics": [{"name": "recall", "value": 0.93}],
    })
    version, plan_hash = run.plan["version"], run.plan["hash"]
    assert run.plan["authorization"]["approval_mode"] == "reviewed_plan"
    assert run.plan["authorization"]["approved_command"]["argv"] == run.plan["target"]["argv"]
    from mo_api.kernel.permissions.tiers import PermissionTable
    from mo_api.repro.lifecycle import ReviewPermissionTable

    arguments = {"argv": run.plan["target"]["argv"], "cwd": ".", "timeout_s": 15}
    run.flow.stage = "smoke"
    gate = ReviewPermissionTable(run, PermissionTable())
    assert gate.decide("run_and_verify", "exec", {**arguments, "argv": ["python", "other.py"]})[0] == "ask"
    assert gate.decide("run_and_verify", "exec", {**arguments, "long_run": True})[0] == "ask"
    assert gate.decide("run_and_verify", "exec", arguments)[0] == "allow"
    assert gate.decide("run_and_verify", "exec", arguments)[0] == "ask"
    run.plan["authorization"]["approval_mode"] = "review_each"
    assert ReviewPermissionTable(run, PermissionTable()).decide("run_and_verify", "exec", arguments)[0] == "ask"
    run.plan["authorization"]["approval_mode"] = "reviewed_plan"
    run.flow.stage = "plan"
    assert not run.workspace.exists()
    svc.approve(run.id, version, plan_hash)
    provider = ScriptedProvider([
        call("stage-probe", "repro_stage", {"stage": "probe"}),
        call("stage-setup", "repro_stage", {"stage": "setup"}),
        call("stage-smoke", "repro_stage", {"stage": "smoke"}),
        call("experiment", "run_and_verify", {"argv": run.plan["target"]["argv"], "timeout_s": 15}),
        call("report", "repro_report", {"verdict": "reproduced", "summary": "目标通过"}),
        ProviderReply("目标通过"),
    ])
    await svc.execute(run.id, version, plan_hash, provider=provider, store=SessionStore(tmp_path / "sessions"))
    await asyncio.wait_for(run.task, 20)
    assert run.status == "done", (run.error, run.timeline)
    assert run.verification["target_verified"], run.steps
    experiment = next(step for step in run.steps if step["stage"] == "smoke")
    private_path = r"D:\private-fixture\worker.py"
    unsafe_trace = f'Traceback (most recent call last):\n  File "{private_path}", line 3\nRuntimeError: password={fixture_secret}'
    experiment["tail"] = unsafe_trace
    run.summary = f'请核对 "{private_path}"、file:///private-fixture/a.py 和 /private-fixture/b.py。'
    run.diagnoses.append({"category": "unknown", "confidence": 1, "evidence_lines": [unsafe_trace],
                          "suggested_fixes": []})
    run.timeline.append({"type": "tool", "call_id": "experiment", "result": json.dumps({
        "verified": False, "outcome": "failed", "stderr_tail": unsafe_trace,
    })})
    app = FastAPI()
    app.include_router(routes.router)
    monkeypatch.setattr(routes, "get_repro_service", lambda: svc)
    detail_url = f"/repro/runs/{run.id}"
    log_url = f"/repro/runs/{run.id}/steps/{experiment['id']}/logs/stdout"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        live = await client.get(detail_url)
        assert live.status_code == 200 and live.json()["plan"] == run.plan
        assert fixture_secret not in live.text and "private-fixture" not in live.text and "Traceback" not in live.text
        assert experiment["tail"] == unsafe_trace and private_path in run.summary
        assert live.json()["target_metrics"][0]["ours"] == 0.93
        log = await client.get(log_url)
        assert log.text.splitlines()[0] == "42" and fixture_secret not in log.text
        response = await client.get(f"/repro/runs/{run.id}/bundle")
        with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
            evidence = json.loads(bundle.read("evidence.json"))
            exported = next(step for step in evidence["steps"] if step["id"] == experiment["id"])["logs"]["stdout"]
            assert exported["status"] == "redacted"
            assert exported["source_sha256"] == experiment["logs"]["stdout"]["sha256"]
            assert fixture_secret.encode() not in bundle.read(exported["path"])
        (run.workspace / experiment["logs"]["stdout"]["path"]).unlink()
        live = (await client.get(detail_url)).json()
        assert live["unavailable_evidence"] == [experiment["id"]]
        assert live["target_metrics"][0]["ours"] is None and live["target_metrics"][0]["evidence"] is None
        assert live["verification"]["target_verified"]
        assert experiment["observations"][0]["value"] == 0.93
        assert (await client.get(log_url)).status_code == 404
        response = await client.get(f"/repro/runs/{run.id}/bundle")
        with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
            assert exported["path"] not in bundle.namelist()
    detail = service.ReproService().get(run.id).to_dict(full=True)
    assert detail["verification"]["target_verified"]
    assert detail["unavailable_evidence"] == [experiment["id"]]
    assert detail["report_version"] == 1
    assert detail["report_md"] == run.report_md
    assert (original / "example.py").read_text(encoding="utf-8") == source_code
    assert {path.name for path in original.iterdir()} == {"example.py", "README.md"}


@pytest.mark.asyncio
async def test_environment_revision_rebinds_attempt_and_rechecks_before_probe(tmp_path, engine, monkeypatch):
    import os
    import platform
    import sys
    from pathlib import Path

    root = tmp_path / "root"
    root.mkdir()
    original = tmp_path / "source"
    original.mkdir()
    (original / "README.md").write_text("# demo", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    svc = service.ReproService()
    monkeypatch.setattr(routes, "get_repro_service", lambda: svc)
    preview = svc.sources().preview(original)
    source = svc.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    previous = await svc.create_planned(source["source_id"], verification_target={
        "kind": "readme_example", "description": "fixture", "source_ref": "README.md",
        "source_files": ["README.md"], "argv": ["python", "-c", "print(42)"], "stdout_regex": "^42$",
    })
    old_binding = {"plan_version": previous.plan["version"], "plan_hash": previous.plan["hash"]}
    svc.approve(previous.id, *old_binding.values())
    svc.sources().copy_to(source["source_id"], previous.workspace)
    previous.task = asyncio.create_task(asyncio.sleep(0))
    await previous.task
    previous.status = "blocked"
    previous.finish("blocked", "原报告", [], None)
    candidate = previous.workspace / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(b"unexecutable test candidate")
    candidate.chmod(0o755)
    base = Path(getattr(sys, "_base_executable", sys.executable)).resolve()
    cfg = candidate.parent.parent / "pyvenv.cfg"
    trusted_config = f"version = {platform.python_version()}\nhome = {base.parent}\n"
    cfg.write_text(trusted_config, encoding="utf-8")
    package = candidate.parent.parent / "fixture_package.py"
    package.write_text("VERSION = 1\n", encoding="utf-8")

    probes = []
    monkeypatch.setattr(service.ReproService, "_confined_preflight", lambda *_: probes.append("probe"))
    app = FastAPI()
    app.include_router(routes.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        old_url = f"/repro/runs/{previous.id}"
        assert (await client.get(old_url)).json()["can_revise_environment"]
        cfg.write_text(f"version = {platform.python_version()}\nhome = {original}\n", encoding="utf-8")
        invalid_home = await client.post(old_url + "/plan/revise-environment", json=old_binding)
        assert invalid_home.status_code == 409 and not probes
        cfg.write_text(trusted_config, encoding="utf-8")
        workspace_readme = previous.workspace / "README.md"
        workspace_readme.write_text("# changed", encoding="utf-8")
        invalid_source = await client.post(old_url + "/plan/revise-environment", json=old_binding)
        assert invalid_source.status_code == 409 and invalid_source.json()["error"] == "SOURCE_CHANGED"
        workspace_readme.write_text("# demo", encoding="utf-8")
        revised = await client.post(old_url + "/plan/revise-environment", json=old_binding)
        assert revised.status_code == 200, revised.text
        run = revised.json()
        assert run["id"] != previous.id and run["attempt"] == previous.attempt + 1
        assert run["status"] == "awaiting_approval" and run["plan"]["version"] == 2
        assert run["plan"]["previous_plan_hash"] == old_binding["plan_hash"]
        assert run["plan"]["target"]["argv"][0] == str(candidate)
        assert run["plan"]["environment"]["workspace_venv"]["manifest_hash"]
        assert (await client.get(old_url)).json()["superseded_by"] == run["id"]
        assert (await client.post(old_url + "/continue", json={"text": ""})).status_code == 409
        assert "原报告" in (await client.get(old_url + "/report")).text
        new_url = f"/repro/runs/{run['id']}"
        assert (await client.post(new_url + "/plan/approve", json=old_binding)).status_code == 409
        binding = {"plan_version": run["plan"]["version"], "plan_hash": run["plan"]["hash"]}
        assert (await client.post(new_url + "/plan/approve", json=binding)).status_code == 200
        assert not probes

        # A changed package must invalidate the complete reviewed environment before probing the interpreter.
        package.write_text("VERSION = 2\n", encoding="utf-8")
        svc = service.ReproService()
        assert (await client.post(new_url + "/execute", json=binding)).status_code == 200
        await asyncio.wait_for(svc.runs[run["id"]].task, 20)
        detail = (await client.get(new_url)).json()
        assert detail["status"] == "failed" and "环境已变化" in detail["error"]
        assert not probes


@pytest.mark.asyncio
@pytest.mark.parametrize("environment_kind", ["standard", "windows-uv-alias"])
async def test_approved_environment_revision_runs_workspace_python(tmp_path, engine, monkeypatch, environment_kind):
    import os
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    from mo_api.kernel.messages import ProviderReply, ToolCall
    from mo_api.kernel.provider import ScriptedProvider
    from mo_api.kernel.sandbox.seam import ConfinedArgv, SandboxProvider
    from mo_api.kernel.session.store import SessionStore

    if environment_kind == "windows-uv-alias" and (os.name != "nt" or not shutil.which("uv")):
        pytest.skip("requires Windows and an existing uv installation")

    class FixtureBackend:
        name = "fixture"

        def available(self):
            return True

        def confine(self, argv, policy):
            return ConfinedArgv(list(argv), "partial", ())

    def call(id_, name, arguments):
        return ProviderReply(None, tool_calls=(ToolCall(id_, name, arguments),))

    root = tmp_path / "root"
    root.mkdir()
    original = tmp_path / "source"
    original.mkdir()
    (original / "README.md").write_text("# demo", encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.kernel.permissions.setup.default_provider",
                        lambda: SandboxProvider([FixtureBackend()]))
    svc = service.ReproService()
    preview = svc.sources().preview(original)
    source = svc.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    previous = await svc.create_planned(source["source_id"], verification_target={
        "kind": "readme_example", "description": "fixture", "source_ref": "README.md",
        "source_files": ["README.md"], "argv": ["python", "-c", "from revised_fixture import value; print(value)"],
        "stdout_regex": "^42$",
    })
    version, plan_hash = previous.plan["version"], previous.plan["hash"]
    svc.approve(previous.id, version, plan_hash)
    svc.sources().copy_to(source["source_id"], previous.workspace)
    previous.task = asyncio.create_task(asyncio.sleep(0))
    await previous.task
    previous.status = "blocked"
    previous.finish("blocked", "原报告", [], None)

    env = previous.workspace / ".venv"
    managed = None
    if environment_kind == "windows-uv-alias":
        managed = next((candidate for candidate in previous.preflight["python"]
                        if Path(candidate["path"]).parent.is_junction()
                        and Path(candidate["canonical_path"]).parent != Path(candidate["path"]).parent), None)
        if managed is None:
            pytest.skip("requires an already installed uv Python version alias")
        subprocess.run([shutil.which("uv"), "--offline", "--no-config", "--cache-dir", str(tmp_path / "uv-cache"),
                        "venv", "--no-python-downloads", "--python", managed["path"], str(env)],
                       env={**os.environ, "TEMP": str(tmp_path), "TMP": str(tmp_path)}, check=True, timeout=30)
    else:
        subprocess.run([sys.executable, "-m", "venv", "--copies", "--without-pip", str(env)],
                       check=True, timeout=30)
    packages = env / ("Lib" if os.name == "nt" else f"lib/python{sys.version_info.major}.{sys.version_info.minor}") / "site-packages"
    (packages / "revised_fixture.py").write_text("value = 42\n", encoding="utf-8")
    revised = await svc.revise_environment(previous.id, version, plan_hash)
    assert revised.workspace == previous.workspace
    assert revised.plan["environment"]["workspace_venv"]["entry_count"] >= 3
    if managed is not None:
        base = revised.plan["environment"]["workspace_venv"]["base_python"]
        assert Path(base["configured_home"]).is_junction()
        assert base["executable"] == managed["canonical_path"] and base["sha256"] == managed["sha256"]
    revised_binding = revised.plan["version"], revised.plan["hash"]
    svc.approve(revised.id, *revised_binding)
    provider = ScriptedProvider([
        call("stage-probe", "repro_stage", {"stage": "probe"}),
        call("stage-setup", "repro_stage", {"stage": "setup"}),
        call("stage-smoke", "repro_stage", {"stage": "smoke"}),
        call("target", "run_and_verify", {"argv": revised.plan["target"]["argv"], "timeout_s": 15}),
        call("report", "repro_report", {"verdict": "reproduced", "summary": "目标通过"}),
        ProviderReply("目标通过"),
    ])
    restarted = service.ReproService()
    live = await restarted.execute(revised.id, *revised_binding, provider=provider,
                                   store=SessionStore(tmp_path / "sessions"))
    await asyncio.wait_for(live.task, 30)
    assert live.status == "done" and live.verification["target_verified"], (live.error, live.steps, live.timeline)
    assert "示例已验证" in live.report_md
    assert live.report_path != previous.report_path
    assert "原报告" in restarted.get(previous.id).report_md
    assert (previous.workspace / previous.report_path).read_text(encoding="utf-8") == previous.report_md
