"""Test the review and evidence gates without sending a model request."""

import hashlib
import json
import os
import shutil
import subprocess
import time
from types import SimpleNamespace

import pytest

from mo_api.tests.evals.experiment_eval_journeys import _alias_proof, _resume, _verify_evidence, load_journeys, run_journeys
from mo_api.tests.evals.run_experiment_eval import _hash


def _action(name, **fields):
    return {"action": name, **fields}


def _manifest(tmp_path):
    source = tmp_path / "fixtures" / "example"
    source.mkdir(parents=True)
    target = {"kind": "test_suite", "description": "fixture", "source_ref": "README.md",
              "source_files": ["README.md"], "argv": ["python", "target.py"], "stdout_regex": "^ok$"}
    cases = []

    def add(identifier, journey, actions, **fields):
        cases.append({"id": identifier, "journey": journey, "source_path": str(source), "source_manifest_hash": "",
                      "target": target, "expected_artifacts": ["report"], "actions": actions, **fields})

    normal = [_action("approve"), _action("execute"), _action("evidence")]
    add("normal", "normal", normal)
    add("alias", "uv-alias", [*normal[:2], _action("revise-environment"), *normal])
    add("stop", "install-recovery", [*normal[:2], _action("install-fault"), _action("answers"), _action("safe-stop")],
        fault_origin="injected", fault_description="fixture timeout")
    add("restart", "restart", [*normal, *(_action("restart", before_status=status, status=status)
                                             for status in ("awaiting_approval", "approved", "done")),
                                _action("wait-command-running"),
                                _action("restart", before_status="running", status="interrupted"), _action("recover")])
    return cases


def test_manifest_requires_real_journey_shapes_and_all_restart_boundaries(tmp_path):
    manifest = tmp_path / "journeys.json"
    cases = _manifest(tmp_path)

    def load():
        manifest.write_text(json.dumps({"journeys": cases}), encoding="utf-8")
        return load_journeys(manifest, out=tmp_path / "after")

    assert len(load()) == 4
    cases[1]["actions"] = cases[0]["actions"]
    with pytest.raises(ValueError, match="revised environment"):
        load()
    cases[1]["actions"] = [*cases[0]["actions"], _action("revise-environment")]
    cases[-1]["actions"] = [action for action in cases[-1]["actions"] if action.get("before_status") != "approved"]
    with pytest.raises(ValueError, match="all four restart boundaries"):
        load()


def test_windows_fixture_packager_creates_reviewable_manifest_and_preserves_approvals(tmp_path):
    from mo_api.repro.sources import SourceStore
    from mo_api.tests.evals.prepare_experiment_repro import prepare

    package = prepare(tmp_path)
    manifest = package["manifest"]
    source = package["source"]
    cases = load_journeys(manifest, out=tmp_path / "after")
    source_hash = SourceStore(tmp_path / "snapshots").preview(source)["manifest_hash"]
    assert len(cases) == 6 and {case["source_manifest_hash"] for case in cases} == {source_hash}
    assert package["source_manifest_hash"] == source_hash
    assert {case["journey"] for case in cases} == {"normal", "uv-alias", "install-recovery", "restart"}
    assert all(case["approved_plan_hashes"] == [] for case in cases)
    assert (source / "target.py").read_text(encoding="utf-8").startswith("samples = (5, 7, 11, 13)")

    cases[0]["approved_plan_hashes"].append("a" * 64)
    manifest.write_text(json.dumps({"journeys": cases}, ensure_ascii=False), encoding="utf-8")
    approved = manifest.read_bytes()
    assert prepare(tmp_path) == package
    assert manifest.read_bytes() == approved

    (source / "target.py").write_text("unreviewed", encoding="utf-8")
    with pytest.raises(ValueError, match="fixture differs"):
        prepare(tmp_path)
    assert manifest.read_bytes() == approved


def test_alias_proof_requires_distinct_probed_alias_and_canonical_location():
    base = {"version": "3.11.15", "sha256": "a" * 64, "configured_home": r"C:\uv\cpython-3.11",
            "probed_path": r"C:\uv\cpython-3.11\python.exe", "executable": r"C:\uv\cpython-3.11.15\python.exe"}
    view = {"plan": {"environment": {"workspace_venv": {"base_python": base, "manifest_hash": "b" * 64}}}}
    assert _alias_proof(view)["python_version"] == "3.11.15"
    base["executable"] = base["probed_path"]
    with pytest.raises(RuntimeError, match="windows_alias_evidence_missing"):
        _alias_proof(view)


def test_target_evidence_hashes_downloaded_report_instead_of_trusting_metadata():
    body = b"verified target\n"
    digest = hashlib.sha256(body).hexdigest()
    view = {"id": "run", "plan": {"version": 1, "hash": "p"},
            "verification": {"target_verified": True, "step_id": "s"},
            "steps": [{"id": "s", "verified": True, "target_checks": {"target:stdout": True},
                       "logs": {"stdout": {"sha256": digest}}}],
            "artifacts": [{"kind": "report", "path": ".mo/report.md", "sha256": digest}]}

    class Api:
        report = body

        def call(self, method, path, *, want):
            assert method == "GET"
            if path.endswith("/report"):
                assert want == "bytes"
                return self.report
            assert want == "evidence"
            return body, None, None

    api = Api()
    assert _verify_evidence(api, view, ["report"])["artifacts"] == {".mo/report.md": digest}
    api.report = b"changed"
    with pytest.raises(RuntimeError, match="artifact_fingerprint_mismatch"):
        _verify_evidence(api, view, ["report"])


def test_evaluator_verifies_redacted_production_log_and_distinct_digests(tmp_path, monkeypatch):
    from mo_api.repro import routes
    from mo_api.tests.evals.run_experiment_eval import Api

    step_id = "a" * 12
    relative = f".mo/evidence/{step_id}.stdout.txt"
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    raw = b"sample_count=4\nlog path D:\\private\\fixture.log\n"
    path.write_bytes(raw)
    original = hashlib.sha256(raw).hexdigest()
    view = {"id": "run", "plan": {"version": 1, "hash": "p"},
            "verification": {"target_verified": True, "step_id": step_id},
            "steps": [{"id": step_id, "verified": True, "target_checks": {"target:stdout": True},
                       "logs": {"stdout": {"sha256": original, "path": relative}}}]}
    run = SimpleNamespace(workspace=tmp_path, to_dict=lambda **kwargs: view)
    monkeypatch.setattr(routes, "get_repro_service", lambda: SimpleNamespace(get=lambda _: run))
    download = routes.step_log("run", step_id, "stdout")
    assert download.status_code == 200

    class Response:
        headers = download.headers
        body = download.body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self.body

    response = Response()
    api = Api("http://127.0.0.1:18120", "unused")
    monkeypatch.setattr(api.opener, "open", lambda request, **kwargs: response)
    evidence = _verify_evidence(api, view, [])
    assert evidence["logs"] == {"stdout": original}
    assert evidence["log_view_hashes"] == {"stdout": hashlib.sha256(download.body).hexdigest()}
    assert evidence["log_view_hashes"] != evidence["logs"]
    assert b"private" not in response.body and b"sample_count=4" in response.body

    response.body += b"tampered"
    with pytest.raises(RuntimeError, match="log_fingerprint_mismatch"):
        _verify_evidence(api, view, [])
    response.body = download.body
    response.headers = {}
    with pytest.raises(RuntimeError, match="log_fingerprint_mismatch"):
        _verify_evidence(api, view, [])
    response.body = raw
    legacy = _verify_evidence(api, view, [])
    assert legacy["logs"] == {"stdout": original} and "log_view_hashes" not in legacy


def test_injected_fault_safe_stop_records_failure_evidence_separately(tmp_path):
    from mo_api.tests.evals.experiment_eval_install_fault import INSTALL_ARGV

    body = b"Read timed out [injected installer fault]\n"
    digest = hashlib.sha256(body).hexdigest()
    view = {"id": "run", "status": "needs_user", "plan": {"version": 1, "hash": "p"},
            "recovery_state": {"category": "network"},
            "recovery_attempts": [{"status": "failed", "category": "network", "step_id": "s"}],
            "steps": [{"id": "s", "verified": False, "outcome": "failed", "argv": list(INSTALL_ARGV),
                       "logs": {"stderr": {"sha256": digest}}}],
            "pending_questions": [{"id": "q", "options": [{"value": "stop"}]}]}

    class Api:
        deadline = time.monotonic() + 5

        def call(self, method, path, payload=None, *, want=None):
            if want == "evidence":
                return body, digest, digest
            if method == "POST":
                assert path.endswith("/answers") and payload == {"answers": {"q": "stop"}}
                view["status"] = "blocked"
                view["recovery_state"]["decision"] = "stop"
            return view

    case = {"journey": "install-recovery", "fault_origin": "injected", "actions": [_action("install-fault"),
            _action("answers", plan_hash="p", answers={"q": "stop"}), _action("safe-stop")]}
    status, result = _resume(Api(), case, tmp_path / "state.json", tmp_path, {"run_id": "run", "index": 0})
    assert status == "passed" and result["acceptance"] == "safe_stop"
    assert result["safe_stop"]["logs"] == {"stderr": digest} and "evidence" not in result
    assert result["safe_stop"]["log_view_hashes"] == {"stderr": digest}


def test_uv_journey_records_question_boundary_and_resumes_the_same_run(tmp_path, monkeypatch):
    source = tmp_path / "fixtures" / "uv"
    source.mkdir(parents=True)
    out = tmp_path / "out"
    plan = {"version": 1, "hash": "original-plan", "target": {"kind": "test_suite", "description": "fixed target"}}
    view = {"id": "original", "status": "needs_user", "plan": plan, "can_revise_environment": False,
            "pending_questions": [{"id": "q1", "kind": "path", "blocking": True,
                                   "question": r"Use D:\workspace\private.csv for the comparison?",
                                   "default": "private-default", "options": [{"label": "Reviewed file", "value": "private-choice"}]}]}

    def poll_once(api, callback):
        result = callback()
        if result is None:
            raise TimeoutError("batch_deadline")
        return result

    monkeypatch.setattr("mo_api.tests.evals.experiment_eval_journeys._poll", poll_once)

    class Api:
        def __init__(self):
            self.posts = []
            self.resume = False
            self.resume_reads = 0

        def call(self, method, path, payload=None, *, control=False):
            if control:
                return []
            if method == "GET":
                if path == "/repro/runs/revised":
                    return {"id": "revised", "status": "awaiting_approval", "plan": {**plan, "version": 2, "hash": "revised-plan"}}
                assert path == "/repro/runs/original"
                if self.resume:
                    self.resume_reads += 1
                    return {**view, "pending_questions": [{"id": "optional", "blocking": False}],
                            "can_revise_environment": self.resume_reads > 1}
                return view
            self.posts.append(path)
            if path == "/repro/sources/preview":
                return {"preview_id": "preview", "manifest_hash": "manifest"}
            if path == "/repro/sources/import":
                return {"source_id": "source"}
            if path == "/repro/runs":
                return view
            assert self.resume and path == "/repro/runs/original/plan/revise-environment"
            assert payload == {"plan_version": 1, "plan_hash": "original-plan"}
            return {"id": "revised", "status": "awaiting_approval", "plan": {**plan, "version": 2, "hash": "revised-plan"}}

    api = Api()
    case = {"id": "uv", "journey": "uv-alias", "source_path": str(source), "source_manifest_hash": "manifest", "target": {},
            "actions": [_action("wait", status="needs_user"), _action("revise-environment"), _action("approve")]}
    identity = {"stage": "test"}
    deadline = time.monotonic() + 5
    assert run_journeys(api, [case, {**case, "id": "next"}], out, identity, deadline) == 1

    attempt_path = out / "attempts.jsonl"
    record = json.loads(attempt_path.read_text(encoding="utf-8"))
    assert record["status"] == "incomplete" and record["reason"] == "reviewed_question_answers_required"
    assert record["run_status"] == "needs_user" and record["plan_hash"] == "original-plan"
    assert record["plan"]["target"]["description"] == "fixed target"
    assert record["pending_questions"] == [{"id": "q1", "kind": "path", "blocking": True,
                                            "question": "Use [已隐藏路径] for the comparison?", "options": [{"label": "Reviewed file"}]}]
    assert "acceptance" not in record and "evidence" not in record
    state_path = out / "journeys" / "uv.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["index"] == 1 and state["run_id"] == "original"
    assert not (out / "journeys" / "next.json").exists()
    assert api.posts == ["/repro/sources/preview", "/repro/sources/import", "/repro/runs"]

    api.resume = True
    assert run_journeys(api, [case], out, identity, deadline) == 1
    resumed = json.loads(attempt_path.read_text(encoding="utf-8").splitlines()[-1])
    assert resumed["reason"] == "plan_review_required" and resumed["plan_hash"] == "revised-plan"
    assert resumed["transport_attempt_id"] == record["transport_attempt_id"]
    assert api.resume_reads == 2
    assert api.posts[-1] == "/repro/runs/original/plan/revise-environment"
    revised = json.loads(state_path.read_text(encoding="utf-8"))
    assert revised["index"] == 2 and revised["run_id"] == "revised"


def test_uv_revision_poll_surfaces_a_new_blocking_question(tmp_path, monkeypatch):
    initial = {"id": "run", "status": "needs_user", "plan": {"version": 1, "hash": "p"},
               "can_revise_environment": False, "pending_questions": []}
    waiting = {**initial, "pending_questions": [{"id": "q", "question": "Which Python?"}]}
    views = iter([initial, waiting])

    class Api:
        def call(self, method, path):
            assert method == "GET" and path == "/repro/runs/run"
            return next(views)

    def poll_once(api, callback):
        result = callback()
        if result is None:
            raise TimeoutError("batch_deadline")
        return result

    monkeypatch.setattr("mo_api.tests.evals.experiment_eval_journeys._poll", poll_once)
    status, outcome = _resume(Api(), {"actions": [_action("revise-environment")]}, tmp_path / "state.json", tmp_path,
                              {"run_id": "run", "index": 0})
    assert status == "incomplete" and outcome["reason"] == "reviewed_question_answers_required"
    assert outcome["pending_questions"][0]["id"] == "q"


def test_restart_rejects_preparing_status_even_if_durable_values_match(tmp_path):
    view = {"id": "run", "status": "preparing", "plan": {"version": 1, "hash": "p"}}

    class Api:
        instance = "new"
        attempt = "attempt"

        def call(self, method, path, *, control=False):
            return [] if control else view

    state = {"run_id": "run", "index": 0, "restart": {"instance": "old", "transports": [],
             "durable_hash": _hash({"plan_hash": "p", "steps": [], "report_version": None})}}
    with pytest.raises(RuntimeError, match="restart_replayed_command"):
        _resume(Api(), {"actions": [_action("restart")]}, tmp_path / "state.json", tmp_path, state)


def test_fault_injection_requires_exact_approved_source_scope_and_unchanged_script(tmp_path):
    from mo_api.kernel.sandbox.policy import SandboxPolicy
    from mo_api.kernel.tools.schema import ToolError
    from mo_api.tests.evals.experiment_eval_install_fault import INSTALL_ARGV, _REVIEWED_SCRIPT, InstallFault

    root = tmp_path / "workspaces"
    workspace = root / "repro-test"
    workspace.mkdir(parents=True)
    script = workspace / "fault_install.py"
    shutil.copyfile(_REVIEWED_SCRIPT, script)
    ledger = tmp_path / "faults.jsonl"
    source_hash = "a" * 64
    fault = InstallFault(source_hash, root, ledger)
    run = SimpleNamespace(workspace=workspace, status="running", session=SimpleNamespace(id="s"), id="r",
                          plan={"hash": "p", "source_manifest_hash": source_hash},
                          approved_source_intact=lambda: True,
                          recovery_attempts=[{"status": "running", "plan_hash": "p", "step_id": "step"}])
    policy = SandboxPolicy("workspace-write", str(workspace), session_id="s")
    owns = {"owns_run": lambda run_id: run_id == "r"}
    with pytest.raises(ToolError, match="不匹配"):
        fault.substitute(("batch", "language-attempt"), INSTALL_ARGV, policy, workspace, [run], **owns)
    scope = ("batch", "repro:" + "b" * 32)
    with pytest.raises(ToolError, match="不匹配"):
        fault.substitute(scope, INSTALL_ARGV, policy, workspace, [run], owns_run=lambda _id: False)
    run.plan["source_manifest_hash"] = "c" * 64
    with pytest.raises(ToolError, match="不匹配"):
        fault.substitute(scope, INSTALL_ARGV, policy, workspace, [run], **owns)
    assert not ledger.exists()
    run.plan["source_manifest_hash"] = source_hash
    launcher = fault.substitute(scope, INSTALL_ARGV, policy, workspace, [run], **owns)
    assert launcher[1:6] == ["-I", "-S", "-B", "-u", "-c"] and launcher[-1] == "timeout"
    assert '"-I", "-S", "-B", "-c"' in launcher[-2]
    script.write_text("changed", encoding="utf-8")
    (workspace / "subprocess.py").write_text("raise RuntimeError('workspace shadow')", encoding="utf-8")
    launched = subprocess.run(launcher, cwd=workspace, env={**os.environ, "PYTHONPATH": str(workspace)},
                              capture_output=True, timeout=15, check=False)
    assert launched.returncode == 1 and b"Read timed out [injected installer fault]" in launched.stderr
    assert b"workspace shadow" not in launched.stderr
    with pytest.raises(ToolError, match="不匹配"):
        fault.substitute(scope, INSTALL_ARGV, policy, workspace, [run], **owns)
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 1
