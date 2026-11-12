"""Reviewed Repro journeys using only the production HTTP entry points."""

from __future__ import annotations

import hashlib
import re
import sys
import time
import uuid
from pathlib import Path, PureWindowsPath

if __package__:
    from .experiment_eval_files import replace_record
    from .experiment_eval_install_fault import INSTALL_ARGV
    from .run_experiment_eval import API_ROOT, CONTROL, REPRO_JOURNEYS, _hash, _json, _poll, _read, _total_usage, append_attempt
else:
    from experiment_eval_files import replace_record
    from experiment_eval_install_fault import INSTALL_ARGV
    from run_experiment_eval import API_ROOT, CONTROL, REPRO_JOURNEYS, _hash, _json, _poll, _read, _total_usage, append_attempt


_ACTIONS = {"approve", "execute", "wait", "cancel", "recover", "revise-environment", "restart", "evidence", "answers",
            "install-fault", "wait-install-running", "wait-command-running", "safe-stop"}
_TERMINAL = {"done", "failed", "blocked", "cancelled", "interrupted", "needs_user"}
_RESTART_COVERAGE = {"awaiting_approval", "approved", "done", "running"}


def _target_terms(value: dict) -> dict:
    from mo_api.repro.contracts import VerificationTarget

    target = VerificationTarget.model_validate(value).model_dump(mode="json")
    if not target["argv"]:
        raise ValueError("journey target must use an explicit Python argument vector")
    target["argv"] = target["argv"][1:]
    return target


def load_journeys(manifest: Path, *, out: Path | None = None) -> list[dict]:
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))

    document = _read(manifest)
    cases = document.get("journeys") if isinstance(document, dict) else None
    if not isinstance(cases, list) or not all(isinstance(case, dict) for case in cases):
        raise ValueError("invalid Repro journey manifest")
    coverage, restart_states, ids = set(), set(), set()
    for case in cases:
        identifier = case.get("id", "")
        journey = case.get("journey")
        actions = case.get("actions")
        if (not isinstance(identifier, str) or not re.fullmatch(r"[a-z0-9-]{1,50}", identifier)
                or identifier in ids or not isinstance(journey, str) or journey not in REPRO_JOURNEYS
                or not isinstance(actions, list)
                or not all(isinstance(action, dict) and action.get("action") in _ACTIONS for action in actions)):
            raise ValueError("invalid Repro journey")
        if not isinstance(case.get("source_manifest_hash"), str) or (case["source_manifest_hash"] and not re.fullmatch(
            r"[0-9a-f]{64}", case["source_manifest_hash"]
        )):
            raise ValueError("invalid source manifest hash")
        if not isinstance(case.get("source_path"), str) or not case["source_path"] or not isinstance(case.get("target"), dict):
            raise ValueError("journey requires a local source and structured target")
        if out is not None:
            fixture = Path(case["source_path"]).resolve()
            if not fixture.is_dir() or not fixture.is_relative_to(out.resolve().parent / "fixtures"):
                raise ValueError("source must be in this evaluation run's local fixture directory")
        _target_terms(case["target"])
        verbs = {action["action"] for action in actions}
        artifacts = case.get("expected_artifacts")
        if (not isinstance(artifacts, list) or not all(isinstance(name, str) and name for name in artifacts)
                or ("evidence" in verbs and not artifacts)):
            raise ValueError("target evidence requires at least one reviewable artifact")
        if not {"approve", "execute"} <= verbs:
            raise ValueError("every journey requires explicit plan approval and execution")
        if journey == "install-recovery":
            if case.get("fault_origin") not in ("injected", "observed_external") or not isinstance(
                case.get("fault_description"), str
            ) or not case["fault_description"].strip():
                raise ValueError("install recovery must identify the observed or injected fault")
            if not {"install-fault", "answers"} <= verbs or not (
                "safe-stop" in verbs or {"wait-install-running", "cancel", "recover", "evidence"} <= verbs
            ):
                raise ValueError("install recovery requires fault evidence and an explicit stop or cancellation recovery")
            if "safe-stop" in verbs and "evidence" in verbs:
                raise ValueError("safe stops and verified installations must use distinct journeys")
        elif "evidence" not in verbs:
            raise ValueError("journey requires fixed target evidence")
        if journey == "uv-alias" and "revise-environment" not in verbs:
            raise ValueError("uv alias journey requires a revised environment plan")
        if journey == "restart":
            if "restart" not in verbs:
                raise ValueError("restart journey requires a service restart boundary")
            for action in actions:
                if action["action"] == "restart":
                    before = action.get("before_status")
                    after = "interrupted" if before == "running" else before
                    if not isinstance(before, str) or before not in _RESTART_COVERAGE or action.get("status") != after:
                        raise ValueError("restart boundary must state expected before and after statuses")
                    restart_states.add(before)
            if any(action.get("before_status") == "running" for action in actions) and not (
                {"wait-command-running", "recover"} <= verbs
            ):
                raise ValueError("unknown command state requires a new recovery plan")
        ids.add(identifier)
        coverage.add(journey)
    if coverage != REPRO_JOURNEYS.keys() or restart_states != _RESTART_COVERAGE:
        raise ValueError("manifest must cover all journey types and all four restart boundaries")
    return cases


def _save(path: Path, value: dict) -> None:
    replace_record(path, _json(value) + "\n")


def _binding(view: dict) -> dict:
    return {"plan_version": view["plan"]["version"], "plan_hash": view["plan"]["hash"]}


def _plan_review(plan: dict) -> dict:
    from mo_api.repro.public_view import _command_args, public_text

    def redact(value):
        if isinstance(value, str):
            return public_text(value)
        if isinstance(value, dict):
            return {public_text(key): redact(item) for key, item in value.items()}
        if isinstance(value, list):
            return [redact(item) for item in value]
        return value

    def fields(data: dict, keys: tuple[str, ...]) -> dict:
        return {key: data[key] for key in keys if key in data}

    def command(data: dict, keys: tuple[str, ...]) -> dict:
        result = fields(data, keys)
        if isinstance(result.get("argv"), list) and all(isinstance(arg, str) for arg in result["argv"]):
            result["argv"] = _command_args(result["argv"])
        return result

    target = plan.get("target") or {}
    authorization = plan.get("authorization") or {}
    environment = plan.get("environment") or {}
    python = environment.get("python") or {}
    approved = authorization.get("approved_command")
    return redact({
        **fields(plan, ("source_manifest_hash", "source_commit", "target_source_hashes", "blockers", "experiment_review")),
        "target": command(target, ("kind", "description", "argv", "cmd", "cwd", "source_ref", "source_files",
                                   "setting", "expected_exit_code", "stdout_regex", "metrics")) or None,
        "authorization": {
            **fields(authorization, ("agent_scope", "additional_commands_require_approval", "installation_requires_approval",
                                     "download_requires_approval", "credentials_require_approval", "model_cost_limit_usd_per_round")),
            "approved_command": command(approved, ("argv", "cmd", "cwd")) if isinstance(approved, dict) else None,
        },
        "environment": {
            "python_version": python.get("version"),
            "python_sha256": python.get("sha256"),
            "base_python_sha256": (python.get("base") or {}).get("sha256"),
            "workspace_venv": bool(environment.get("workspace_venv")),
        },
    })


def _log_hashes(api, view: dict, step: dict, *, required_markers: dict | None = None) -> tuple[dict, dict]:
    hashes, view_hashes = {}, {}
    for stream, ref in (step.get("logs") or {}).items():
        if stream not in {"stdout", "stderr"} or not ref.get("sha256"):
            continue
        body, source_sha, view_sha = api.call("GET", f"/repro/runs/{view['id']}/steps/{step['id']}/logs/{stream}",
                                              want="evidence")
        digest = hashlib.sha256(body).hexdigest()
        if source_sha is not None or view_sha is not None:
            if source_sha != ref["sha256"] or view_sha != digest:
                raise RuntimeError("log_fingerprint_mismatch")
            view_hashes[stream] = view_sha
        elif digest != ref["sha256"]:
            raise RuntimeError("log_fingerprint_mismatch")
        marker = (required_markers or {}).get(stream)
        if marker and marker not in body:
            raise RuntimeError("injected_installer_output_missing")
        hashes[stream] = ref["sha256"]
    return hashes, view_hashes


def _report_hash(api, view: dict, expected_artifacts: list[str]) -> dict:
    records = {item["path"]: item for item in view.get("artifacts", ()) if item.get("path") and item.get("sha256")}
    result = {}
    for name in expected_artifacts:
        item = (next((record for record in records.values() if record.get("kind") == "report"), None)
                if name == "report" else records.get(name))
        if not item:
            raise RuntimeError("expected_artifact_missing")
        if item.get("kind") != "report":
            raise RuntimeError("artifact_download_unavailable")
        body = api.call("GET", f"/repro/runs/{view['id']}/report", want="bytes")
        digest = hashlib.sha256(body).hexdigest()
        if digest != item["sha256"]:
            raise RuntimeError("artifact_fingerprint_mismatch")
        result[item["path"]] = digest
    return result


def _verify_evidence(api, view: dict, expected_artifacts: list[str]) -> dict:
    verification = view.get("verification") or {}
    step_id = verification.get("step_id")
    if not verification.get("target_verified") or not step_id:
        raise RuntimeError("target_unverified")
    step = next((row for row in view["steps"] if row["id"] == step_id), {})
    if not step.get("verified") or not step.get("target_checks") or not all(step["target_checks"].values()):
        raise RuntimeError("target_checks_missing")
    logs, log_view_hashes = _log_hashes(api, view, step)
    if not logs.get("stdout"):
        raise RuntimeError("stdout_evidence_missing")
    artifacts = _report_hash(api, view, expected_artifacts)
    return {"run_id": view["id"], "step_id": step_id, "plan_hash": _binding(view)["plan_hash"],
            "logs": logs, "artifacts": artifacts, "target": verification.get("kind"),
            **({"log_view_hashes": log_view_hashes} if log_view_hashes else {}),
            "observations": [{k: row.get(k) for k in ("metric", "value", "unit", "line", "stream")}
                             for row in step.get("observations", ())]}


def _alias_proof(view: dict) -> dict:
    venv = (view["plan"].get("environment") or {}).get("workspace_venv") or {}
    base = venv.get("base_python") or {}
    home = PureWindowsPath(base.get("configured_home") or "")
    executable = PureWindowsPath(base.get("executable") or "")
    probed = PureWindowsPath(base.get("probed_path") or "")
    if (not home.is_absolute() or not executable.is_absolute() or probed.parent != home
            or executable.parent == home or not base.get("sha256") or not venv.get("manifest_hash")):
        raise RuntimeError("windows_alias_evidence_missing")
    return {"python_version": base.get("version"), "base_sha256": base["sha256"],
            "workspace_venv_sha256": venv["manifest_hash"]}


def _installer_evidence(api, view: dict, *, cancelled: bool = False, injected: bool = False) -> dict:
    status = "cancelled" if cancelled else "failed"
    attempts = view.get("recovery_attempts") or []
    attempt = next((row for row in reversed(attempts) if row.get("status") == status
                    and row.get("category") == ("cancelled" if cancelled else "network")), None)
    step = next((row for row in view.get("steps", []) if attempt and row["id"] == attempt.get("step_id")), None)
    if not step or step.get("verified") or step.get("outcome") != status:
        raise RuntimeError("installation_step_evidence_missing")
    markers = None
    if injected:
        if tuple(step.get("argv") or ()) != INSTALL_ARGV:
            raise RuntimeError("injected_installer_command_mismatch")
        markers = ({"stdout": b"fixture installer retry started"} if cancelled
                   else {"stderr": b"Read timed out [injected installer fault]"})
    logs, log_view_hashes = _log_hashes(api, view, step, required_markers=markers)
    if not logs.get("stderr" if not cancelled else "stdout"):
        raise RuntimeError("installation_log_evidence_missing")
    return {"run_id": view["id"], "step_id": step["id"], "outcome": status, "logs": logs,
            **({"log_view_hashes": log_view_hashes} if log_view_hashes else {}),
            "attempt_count": len(attempts), "plan_hash": _binding(view)["plan_hash"]}


def _wait_status(api, run_id: str, statuses: set[str]) -> dict:
    def ready():
        view = api.call("GET", f"/repro/runs/{run_id}")
        if view["status"] in statuses:
            return view
        if view["status"] in _TERMINAL:
            raise RuntimeError("unexpected_repro_status")
        return None
    return _poll(api, ready)


def _waiting_for_blocking_question(view: dict) -> bool:
    return view["status"] == "needs_user" and any(
        question.get("blocking", True) for question in view.get("pending_questions", ())
    )


def _question_review(question: dict) -> dict:
    from mo_api.repro.public_view import public_text

    review = {key: public_text(value) if isinstance(value, str) else value
              for key in ("id", "kind", "topic", "question", "why", "round")
              if (value := question.get(key)) is not None}
    review["blocking"] = question.get("blocking", True)
    review["options"] = [{"label": public_text(option["label"])} for option in question.get("options", ())
                         if isinstance(option.get("label"), str)]
    return review


def _command_started(view: dict, step_id: str | None = None) -> bool:
    return any(step.get("kind") == "command" and step.get("status") == "running"
               and step.get("last_output_at") is not None and (step_id is None or step["id"] == step_id)
               for step in view.get("steps", ()))


def _resume(api, case: dict, path: Path, out: Path, state: dict) -> tuple[str, dict]:
    if "run_id" not in state:
        # Sources must be staged in the evaluation tree and reviewed before import.
        root = out.parent.resolve()
        source = Path(case["source_path"]).resolve()
        if not source.is_dir() or not source.is_relative_to(root / "fixtures"):
            raise ValueError("source must be in this evaluation run's local fixture directory")
        preview = api.call("POST", "/repro/sources/preview", {"path": str(source)})
        if preview["manifest_hash"] != case["source_manifest_hash"]:
            return "incomplete", {"reason": "source_review_required", "source_manifest_hash": preview["manifest_hash"]}
        imported = api.call("POST", "/repro/sources/import",
                            {"preview_id": preview["preview_id"], "manifest_hash": preview["manifest_hash"]})
        view = api.call("POST", "/repro/runs", {
            "source_id": imported["source_id"], "verification_target": case["target"], "notes": case.get("notes", ""),
        })
        state.update(run_id=view["id"], index=0)
        _save(path, state)
    actions = case["actions"]
    while state["index"] < len(actions):
        action = actions[state["index"]]
        verb = action["action"]
        run_id = state["run_id"]
        endpoint = f"/repro/runs/{run_id}"
        view = api.call("GET", endpoint)
        if verb == "wait":
            view = _wait_status(api, run_id, {action["status"]})
        elif verb == "approve":
            binding = _binding(view)
            if binding["plan_hash"] not in case.get("approved_plan_hashes", ()):
                return "incomplete", {"reason": "plan_review_required", "run_id": run_id, **binding,
                                      "plan": _plan_review(view["plan"])}
            if view["status"] == "awaiting_approval":
                view = api.call("POST", f"{endpoint}/plan/approve", binding)
            if view["status"] != "approved":
                raise RuntimeError("approval_started_execution")
        elif verb == "execute":
            binding = _binding(view)
            if view["status"] != "approved" or binding["plan_hash"] not in case.get("approved_plan_hashes", ()):
                raise RuntimeError("explicit_approved_plan_required")
            view = api.call("POST", f"{endpoint}/execute", binding)
        elif verb == "install-fault":
            if view["status"] != "needs_user" or (view.get("recovery_state") or {}).get("category") != "network":
                raise RuntimeError("installer_network_fault_not_observed")
            state["install_fault"] = _installer_evidence(api, view, injected=case.get("fault_origin") == "injected")
        elif verb in {"wait-install-running", "wait-command-running"}:
            def command_running():
                candidate = api.call("GET", endpoint)
                running = _command_started(candidate)
                if verb == "wait-install-running":
                    running = any(item.get("status") == "running"
                                  and item.get("previous_step_id") == state["install_fault"]["step_id"]
                                  and _command_started(candidate, item["step_id"])
                                  for item in candidate.get("recovery_attempts", ()))
                if running:
                    return candidate
                if candidate["status"] in _TERMINAL:
                    raise RuntimeError("approved_command_not_running")
                return None

            view = _poll(api, command_running)
        elif verb == "cancel":
            api.call("POST", f"{endpoint}/cancel", {})
            view = _wait_status(api, run_id, {"cancelled"})
            if case.get("journey") == "install-recovery":
                state["install_cancel"] = _installer_evidence(api, view, cancelled=True,
                                                               injected=case.get("fault_origin") == "injected")
        elif verb == "safe-stop":
            fault = state.get("install_fault") or {}
            if (view["status"] != "blocked" or (view.get("recovery_state") or {}).get("decision") != "stop"
                    or _installer_evidence(api, view, injected=case.get("fault_origin") == "injected") != fault):
                raise RuntimeError("install_safe_stop_not_observed")
            state["safe_stop"] = fault
        elif verb in {"recover", "revise-environment"}:
            route = "recover" if verb == "recover" else "plan/revise-environment"
            if verb == "revise-environment" and not view.get("can_revise_environment"):
                def revision_ready():
                    candidate = api.call("GET", endpoint)
                    if candidate.get("can_revise_environment") or _waiting_for_blocking_question(candidate):
                        return candidate
                    return None

                if not _waiting_for_blocking_question(view):
                    view = _poll(api, revision_ready)
                if not view.get("can_revise_environment"):
                    return "incomplete", {
                        "reason": "reviewed_question_answers_required", "run_id": run_id, "run_status": view["status"],
                        **_binding(view), "plan": _plan_review(view["plan"]),
                        "pending_questions": [_question_review(question) for question in view["pending_questions"]],
                    }
            previous = _binding(view)
            view = api.call("POST", f"{endpoint}/{route}", previous)
            if view["status"] != "awaiting_approval" or _binding(view)["plan_hash"] == previous["plan_hash"]:
                raise RuntimeError("recovery_reused_permission")
            state["run_id"] = view["id"]
        elif verb == "answers":
            if not action.get("answers") or action.get("plan_hash") != _binding(view)["plan_hash"]:
                return "incomplete", {"reason": "reviewed_question_answers_required", "run_id": run_id, **_binding(view),
                                      "choices": {item["id"]: [option["value"] for option in item.get("options", ())]
                                                  for item in view.get("pending_questions", ())}}
            allowed = {item["id"] for item in view.get("pending_questions", ())}
            if set(action["answers"]) - allowed:
                raise RuntimeError("stale_questions")

            def answer_after_round():
                try:
                    return api.call("POST", f"{endpoint}/answers", {"answers": action["answers"]})
                except RuntimeError as exc:
                    if str(exc) != "RUN_BUSY":
                        raise
                    return None

            view = _poll(api, answer_after_round)
        elif verb == "restart":
            before = state.get("restart")
            durable = {
                "plan_hash": _binding(view)["plan_hash"],
                "steps": [{k: step.get(k) for k in ("id", "outcome", "verified", "logs")} for step in view.get("steps", ())],
                "report_version": view.get("report_version"),
            }
            if not before:
                if action.get("before_status") != view["status"]:
                    raise RuntimeError("unexpected_pre_restart_status")
                if view["status"] == "running" and not _command_started(view):
                    raise RuntimeError("restart_missing_running_command")
                state["restart"] = {"instance": api.instance, "durable_hash": _hash(durable),
                                    "transports": api.call("GET", f"{CONTROL}/attempts/{api.attempt}", control=True)}
                _save(path, state)
                return "incomplete", {"reason": "restart_isolated_service", "run_id": run_id,
                                      "status_before_restart": view["status"]}
            if before["instance"] == api.instance:
                return "incomplete", {"reason": "restart_isolated_service", "run_id": run_id}
            if _hash(durable) != before["durable_hash"]:
                raise RuntimeError("durable_state_changed_on_read")
            if api.call("GET", f"{CONTROL}/attempts/{api.attempt}", control=True) != before["transports"]:
                raise RuntimeError("restart_read_sent_model_call")
            if view.get("status") in {"running", "starting", "preparing"}:
                raise RuntimeError("restart_replayed_command")
            state.pop("restart")
        elif verb == "evidence":
            if _target_terms(view["plan"]["target"]) != _target_terms(case["target"]):
                raise RuntimeError("fixed_target_changed")
            state["evidence"] = _verify_evidence(api, view, case.get("expected_artifacts", []))
            if case.get("journey") == "uv-alias":
                state["evidence"]["windows_uv_alias"] = _alias_proof(view)
        if action.get("status") and view.get("status") != action["status"]:
            raise RuntimeError("unexpected_repro_status")
        state["index"] += 1
        state.setdefault("events", []).append({"action": verb, "status": view["status"], "run_id": view["id"]})
        _save(path, state)
    acceptance = "safe_stop" if "safe_stop" in state else "verified_target" if "evidence" in state else None
    if acceptance and (state.get("safe_stop") or state.get("evidence"))["run_id"] != state["run_id"]:
        raise RuntimeError("stale_journey_evidence")
    if case.get("journey") == "install-recovery" and acceptance == "verified_target" and not (
        "install_fault" in state and "install_cancel" in state
    ):
        raise RuntimeError("installation_recovery_evidence_missing")
    return ("passed" if acceptance else "incomplete", {
        "run_id": state["run_id"], "journey_events": state["events"], "acceptance": acceptance,
        **{key: case[key] for key in ("fault_origin", "fault_description") if key in case},
        **{key: state[key] for key in ("evidence", "safe_stop", "install_fault", "install_cancel") if key in state},
    })


def run_journeys(api, manifest: Path | list[dict], out: Path, identity: dict, deadline: float) -> int:
    cases = load_journeys(manifest, out=out) if isinstance(manifest, Path) else manifest
    failed = 0
    for case in cases:
        # Review values may be added after preview without changing the fixed target or action sequence.
        locked = _hash({key: value for key, value in case.items()
                        if key not in {"source_manifest_hash", "approved_plan_hashes", "actions"}}
                       | {"actions": [{k: v for k, v in action.items() if k not in {"answers", "plan_hash"}}
                                      for action in case["actions"]]})
        path = out / "journeys" / f"{case['id']}.json"
        state = _read(path) if path.exists() else {"attempt_id": f"repro:{uuid.uuid4().hex}", "locked": locked}
        if state["locked"] != locked:
            raise ValueError("journey changed; start a new journey id")
        if state.get("recorded_pass"):
            continue
        _save(path, state)
        api.attempt = state["attempt_id"]
        api.deadline = deadline
        started = time.monotonic()
        try:
            status, outcome = _resume(api, case, path, out, state)
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            status = "incomplete" if isinstance(exc, TimeoutError) else "failed"
            error = str(exc)
            outcome = {"reason": error if re.fullmatch(r"[A-Za-z0-9_]{1,60}", error) else type(exc).__name__,
                       "run_id": state.get("run_id")}
        outcome.setdefault("journey_events", state.get("events", []))
        for key in ("evidence", "install_fault", "install_cancel", "safe_stop"):
            if key in state:
                outcome.setdefault(key, state[key])
        transports = api.call("GET", f"{CONTROL}/attempts/{api.attempt}", control=True)
        append_attempt(out, {
            "attempt_id": f"{api.attempt}:{uuid.uuid4().hex}", "transport_attempt_id": api.attempt,
            "sample_id": f"repro-{case['id']}", "round": 1, "channel": "repro", "status": status,
            "expected_acceptance": "safe_stop" if any(action["action"] == "safe-stop" for action in case["actions"]) else "verified_target",
            "seconds": round(time.monotonic() - started, 3), "usage": _total_usage(transports),
            "transports": transports, **outcome,
        }, identity)
        if status == "passed":
            state["recorded_pass"] = True
            _save(path, state)
        else:
            failed += 1
            if status == "incomplete" and outcome.get("reason") in {
                "source_review_required", "plan_review_required", "reviewed_question_answers_required",
                "restart_isolated_service", "batch_deadline",
            }:
                break
    return failed
