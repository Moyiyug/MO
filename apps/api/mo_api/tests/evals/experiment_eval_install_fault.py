"""Opt-in substitution of a reviewed offline installer for the Windows acceptance fixture."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path


INSTALL_ARGV = ("uv", "--offline", "--no-config", "pip", "install", "--no-index", "mo-fixture==1.0")
_SCRIPT = "fault_install.py"
_REVIEWED_SCRIPT = Path(__file__).resolve().parents[1] / "fixtures" / "experiment_reliability" / "repro" / _SCRIPT


class InstallFault:
    def __init__(self, source_hash: str, workspace_root: Path, ledger: Path) -> None:
        if not re.fullmatch(r"[0-9a-f]{64}", source_hash):
            raise ValueError("fault injection requires a reviewed source SHA-256")
        self.source_hash = source_hash
        self.workspace_root = workspace_root.resolve()
        self.ledger = ledger
        self.script_hash = hashlib.sha256(_REVIEWED_SCRIPT.read_bytes()).hexdigest()

    def substitute(self, scope, argv, policy, cwd, runs, *, owns_run):
        if tuple(argv) != INSTALL_ARGV:
            return argv
        from mo_api.kernel.tools.schema import ToolError
        from mo_api.repro.sources import _local_root, _open_source_file

        def refuse():
            return ToolError("EVAL_FAULT_SCOPE_MISMATCH", "安装故障注入与已审查的复现来源或运行不匹配。")

        workspace = Path(policy.workspace_root)
        try:
            _local_root(workspace)
            if (not scope or not re.fullmatch(r"repro:[0-9a-f]{32}", scope[1])
                    or policy.mode != "workspace-write"
                    or workspace.parent != self.workspace_root or Path(cwd or workspace).resolve() != workspace):
                raise refuse()
            run = next((run for run in runs if run.workspace == workspace and run.status == "running"
                        and run.session and run.session.id == policy.session_id), None)
            if (run is None or not owns_run(run.id) or not run.plan
                    or run.plan["source_manifest_hash"] != self.source_hash
                    or not run.approved_source_intact or not run.approved_source_intact()):
                raise refuse()
            attempts = run.recovery_attempts
            if not 1 <= len(attempts) <= 2:
                raise refuse()
            attempt = attempts[-1]
            if attempt["status"] != "running" or attempt["plan_hash"] != run.plan["hash"]:
                raise refuse()
            if len(attempts) == 2 and (attempts[0].get("category") != "network"
                                       or attempt.get("previous_step_id") != attempts[0]["step_id"]
                                       or not attempt.get("answer_event_id")):
                raise refuse()
            script = workspace / _SCRIPT
            with _open_source_file(script) as handle:
                data = handle.read(16 * 1024 + 1)
            if len(data) > 16 * 1024 or hashlib.sha256(data).hexdigest() != self.script_hash:
                raise refuse()
        except (OSError, ValueError, KeyError) as exc:
            raise refuse() from exc
        mode = "timeout" if len(attempts) == 1 else "wait"
        with self.ledger.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"attempt": scope[1], "run_id": run.id, "plan_hash": run.plan["hash"],
                                     "source_manifest_hash": self.source_hash, "step_id": attempt["step_id"],
                                     "mode": mode}, sort_keys=True) + "\n")
        return [sys.executable, "-I", "-S", "-B", "-u", "-c", data.decode("utf-8"), mode]
