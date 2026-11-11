"""Exercise durable approval, execution claims and read-only history through the HTTP surface."""
import asyncio
import io
import json
import zipfile

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from mo_api.repro import routes, service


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
        created = await client.post("/repro/runs", json={"source_id": imported["source_id"]})
        assert created.status_code == 200, created.text
        run = created.json()
        assert run["status"] == "awaiting_approval" and run["preflight"]["python"]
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
    source_code = f"print(42)\nprint('HF_TOKEN={fixture_secret}')\n"
    (original / "example.py").write_text(source_code, encoding="utf-8")
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.kernel.permissions.setup.default_provider",
                        lambda: SandboxProvider([FixtureBackend()]))
    svc = service.ReproService()
    preview = svc.sources().preview(original)
    imported = svc.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    run = await svc.create_planned(imported["source_id"], verification_target={
        "kind": "readme_example", "description": "输出 42", "source_ref": "README.md:2",
        "source_files": ["README.md", "example.py"], "argv": ["python", "example.py"],
        "stdout_regex": "^42$",
    })
    version, plan_hash = run.plan["version"], run.plan["hash"]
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
    app = FastAPI()
    app.include_router(routes.router)
    monkeypatch.setattr(routes, "get_repro_service", service.ReproService)
    log_url = f"/repro/runs/{run.id}/steps/{experiment['id']}/logs/stdout"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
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
async def test_approved_environment_revision_runs_workspace_python(tmp_path, engine, monkeypatch):
    import os
    import subprocess
    import sys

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
    subprocess.run([sys.executable, "-m", "venv", "--copies", "--without-pip", str(env)],
                   check=True, timeout=30)
    packages = env / ("Lib" if os.name == "nt" else f"lib/python{sys.version_info.major}.{sys.version_info.minor}") / "site-packages"
    (packages / "revised_fixture.py").write_text("value = 42\n", encoding="utf-8")
    revised = await svc.revise_environment(previous.id, version, plan_hash)
    assert revised.workspace == previous.workspace
    assert revised.plan["environment"]["workspace_venv"]["entry_count"] >= 3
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
