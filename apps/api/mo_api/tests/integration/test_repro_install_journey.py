"""Offline Windows Repro acceptance with a real injected installer subprocess."""

import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from mo_api.kernel.messages import ProviderReply, ToolCall
from mo_api.kernel.permissions.broker import ApprovalBroker
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.sandbox.seam import ConfinedArgv, SandboxProvider
from mo_api.kernel.session.store import SessionStore
from mo_api.main import create_app
from mo_api.repro import routes, service
from mo_api.tests.evals.experiment_eval_install_fault import INSTALL_ARGV, InstallFault


SOURCE = Path(__file__).parents[1] / "fixtures" / "experiment_reliability" / "repro"
INSTALL = list(INSTALL_ARGV)
TARGET = {
    "kind": "test_suite", "description": "固定四项 CPU 校验", "source_ref": "README.md",
    "source_files": ["README.md", "target.py"], "argv": ["python", "target.py"],
    "stdout_regex": "(?m)^sample_count=4$", "metrics": [{"name": "sample_count", "value": 4}],
}


def _reply(call_id, tool, args):
    return ProviderReply(None, tool_calls=(ToolCall(call_id, tool, args),))


def _binding(view):
    return {"plan_version": view["plan"]["version"], "plan_hash": view["plan"]["hash"]}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows installer fault and process tree acceptance")
@pytest.mark.parametrize("recovery_choice", ["stop", "retry_approved_index"])
async def test_installer_fault_preserves_evidence_and_respects_recovery_choice(tmp_path, engine, monkeypatch, recovery_choice):
    psutil = pytest.importorskip("psutil")
    root = tmp_path / "workspaces"
    root.mkdir()
    installs = []
    fault_ledger = tmp_path / "install-faults.jsonl"
    fault = None

    class FaultBackend:
        name = "local-install-fault"

        def available(self):
            return True

        def confine(self, argv, policy):
            if argv == INSTALL:
                argv = fault.substitute(("batch", "repro:" + "a" * 32), argv, policy,
                                        policy.execution_cwd, current.runs.values(),
                                        owns_run=lambda run_id: run_id in current.runs)
                installs.append(list(argv))
            return ConfinedArgv(list(argv), "partial", ())

    broker = ApprovalBroker(timeout=20)
    monkeypatch.setenv("MO_AGENT_KERNEL", "1")
    monkeypatch.setattr("mo_api.kernel.permissions.broker.get_broker", lambda: broker)
    monkeypatch.setattr("mo_api.kernel.permissions.setup.default_provider", lambda: SandboxProvider([FaultBackend()]))
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    current = service.ReproService()
    monkeypatch.setattr(routes, "get_repro_service", lambda: current)
    providers = []
    original_execute = service.ReproService.execute

    async def execute_with_fixture(self, *args, **kwargs):
        provider = providers.pop(0)
        return await original_execute(self, *args, provider=provider, store=SessionStore(tmp_path / "sessions"), **kwargs)

    monkeypatch.setattr(service.ReproService, "execute", execute_with_fixture)

    async def wait_for(fetch):
        async with asyncio.timeout(15):
            while not (value := await fetch()):
                await asyncio.sleep(0.02)
            return value

    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        async def post(path, body):
            response = await client.post(path, json=body)
            assert response.status_code == 200, response.text
            return response.json()

        async def get(path):
            response = await client.get(path)
            assert response.status_code == 200, response.text
            return response.json()

        async def approve_installer(session_id, prior_attempts):
            async def pending():
                return (await get(f"/kernel/approvals?session_id={session_id}"))["items"]

            request, = await wait_for(pending)
            assert request["tool"] == "run_and_verify" and request["detail"]["argv"] == INSTALL
            assert len(installs) == prior_attempts
            await post(f"/kernel/approvals/{request['id']}", {"outcome": "allowed-once"})

        async def assert_log(url, step, stream, content):
            response = await client.get(f"{url}/steps/{step['id']}/logs/{stream}")
            assert response.status_code == 200 and content in response.content
            assert response.headers["X-Repro-Evidence-SHA256"] == step["logs"][stream]["sha256"]
            assert response.headers["X-Repro-View-SHA256"] == hashlib.sha256(response.content).hexdigest()

        preview = await post("/repro/sources/preview", {"path": str(SOURCE.resolve())})
        fault = InstallFault(preview["manifest_hash"], root, fault_ledger)
        source = await post("/repro/sources/import", {key: preview[key] for key in ("preview_id", "manifest_hash")})
        plan = await post("/repro/runs", {"source_id": source["source_id"], "verification_target": TARGET})
        url = f"/repro/runs/{plan['id']}"
        provider = ScriptedProvider([
            _reply("probe", "repro_stage", {"stage": "probe"}),
            _reply("setup", "repro_stage", {"stage": "setup"}),
            _reply("install-1", "run_and_verify", {"argv": INSTALL, "timeout_s": 20}),
            _reply("install-2", "run_and_verify", {"argv": INSTALL, "timeout_s": 20}),
        ])
        providers.append(provider)
        assert (await post(f"{url}/plan/approve", _binding(plan)))["status"] == "approved"
        assert not provider.requests and not installs
        await post(f"{url}/execute", _binding(plan))
        run = current.runs[plan["id"]]

        async def session_ready():
            return run.session.id if run.session is not None else None

        await approve_installer(await wait_for(session_ready), 0)
        await asyncio.wait_for(run.task, 15)
        failed = await get(url)
        assert failed["status"] == "needs_user" and len(installs) == 1
        assert failed["recovery_state"]["category"] == "network" and failed["recovery_state"]["attempts_remaining"] == 1
        failed_step = failed["steps"][-1]
        assert failed_step["outcome"] == "failed" and failed_step["verified"] is False
        await assert_log(url, failed_step, "stderr", b"Read timed out [injected installer fault]")
        card, = failed["pending_questions"]
        before = len(provider.requests)
        answered = await post(f"{url}/answers", {"answers": {card["id"]: recovery_choice}})
        if recovery_choice == "stop":
            assert answered["status"] == "blocked" and len(provider.requests) == before and len(installs) == 1
            resumed = await client.post(f"{url}/continue", json={})
            if resumed.status_code == 200:
                await asyncio.wait_for(run.task, 10)
            assert resumed.status_code == 409 and resumed.json()["error"] == "INSTALL_RECOVERY_PLAN_REQUIRED"
            current = service.ReproService()
            history = await get(url)
            assert history["recovery_state"]["decision"] == "stop"
            assert history["recovery_attempts"] == answered["recovery_attempts"]
            await assert_log(url, failed_step, "stderr", b"injected installer fault")
            assert len(provider.requests) == before
            assert [json.loads(line)["mode"] for line in fault_ledger.read_text(encoding="utf-8").splitlines()] == ["timeout"]
            return

        await approve_installer(run.session.id, 1)
        marker = run.workspace / ".mo" / "install-retry-processes"

        async def retry_started():
            return marker.read_text(encoding="ascii") if marker.is_file() else None

        processes = [psutil.Process(int(pid)) for pid in (await wait_for(retry_started)).split()]
        assert len(processes) == 2 and len(installs) == 2
        await post(f"{url}/cancel", {})
        await asyncio.wait_for(run.task, 5)
        assert all(not process.is_running() or process.status() == psutil.STATUS_ZOMBIE for process in processes)
        cancelled = await get(url)
        assert cancelled["status"] == "cancelled" and len(cancelled["recovery_attempts"]) == 2
        retry = cancelled["steps"][-1]
        assert retry["outcome"] == "cancelled"
        await assert_log(url, retry, "stdout", b"fixture installer retry started")

        current = service.ReproService()
        previous_requests = len(provider.requests)
        history = await get(url)
        assert history["recovery_attempts"] == cancelled["recovery_attempts"]
        await assert_log(url, failed_step, "stderr", b"injected installer fault")
        await assert_log(url, retry, "stdout", b"fixture installer retry started")
        assert len(provider.requests) == previous_requests
        draft = await post(f"{url}/recover", _binding(plan))
        assert draft["status"] == "awaiting_approval" and _binding(draft) != _binding(plan)
        assert draft["plan"]["previous_run_id"] == plan["id"] and len(installs) == 2
        candidate = f"/repro/runs/{draft['id']}"
        final_provider = ScriptedProvider([
            _reply("probe", "repro_stage", {"stage": "probe"}),
            _reply("setup", "repro_stage", {"stage": "setup"}),
            _reply("target", "run_and_verify", {"argv": draft["plan"]["target"]["argv"], "timeout_s": 10}),
            _reply("report", "repro_report", {"verdict": "reproduced", "summary": "固定目标通过"}),
        ])
        providers.append(final_provider)
        assert (await post(f"{candidate}/plan/approve", _binding(draft)))["status"] == "approved"
        assert not final_provider.requests
        await post(f"{candidate}/execute", _binding(draft))
        await asyncio.wait_for(current.runs[draft["id"]].task, 15)
        finished = await get(candidate)
        assert finished["status"] == "done" and finished["verification"]["target_verified"]
        verified = next(step for step in finished["steps"] if step["id"] == finished["verification"]["step_id"])
        await assert_log(candidate, verified, "stdout", b"sample_count=4")
        report = await client.get(f"{candidate}/report")
        assert report.status_code == 200
        assert hashlib.sha256(report.content).hexdigest() in {item["sha256"] for item in finished["artifacts"]}
        assert len(installs) == 2
        assert [json.loads(line)["mode"] for line in fault_ledger.read_text(encoding="utf-8").splitlines()] == ["timeout", "wait"]
