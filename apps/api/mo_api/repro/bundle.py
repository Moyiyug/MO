"""Build a small export from recorded manifests, never by archiving the workspace."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile

from .persistence import clean_text, read_verified_log, scrub

LOG_LIMIT = 256 * 1024
TOTAL_LOG_LIMIT = 2 * 1024 * 1024


def build_bundle(run, source: dict | None) -> bytes:
    details = run.to_dict(full=True)
    plan = details.get("plan") or {}
    steps = details.get("steps") or []
    workspace = getattr(run, "workspace", None)
    evidence, exported_logs = [], {}
    budget = TOTAL_LOG_LIMIT
    for step in steps:
        if not step.get("logs"):
            continue
        entry = {k: step[k] for k in ("id", "seq", "stage", "kind", "command", "argv", "cwd",
                                      "exit_code", "outcome", "verified", "checks", "target_checks",
                                      "metrics", "observations") if k in step}
        entry["logs"] = {}
        for stream, ref in step["logs"].items():
            metadata = {"source_sha256": ref.get("sha256"), "status": "unavailable_or_over_limit"}
            data = read_verified_log(workspace, step["id"], stream, ref, min(LOG_LIMIT, budget))
            if data is not None:
                text = clean_text(data.decode("utf-8", "replace"))
                if workspace:
                    text = text.replace(str(workspace), "[workspace]")
                export = text.encode("utf-8")
                if len(export) <= budget:
                    name = f"logs/{step['id']}.{stream}.txt"
                    exported_logs[name] = export
                    budget -= len(export)
                    metadata.update(path=name, sha256=hashlib.sha256(export).hexdigest(),
                                    status="included" if export == data else "redacted")
            entry["logs"][stream] = metadata
        if "observations" in entry:
            entry["observations"] = [
                {**obs, "log": entry["logs"].get(obs.get("stream"))} for obs in entry["observations"]
            ]
        evidence.append(entry)
    source = {k: v for k, v in (source or {}).items()
              if k in {"source_id", "display_name", "repo_url", "commit", "manifest_hash", "entries", "total_bytes"}}
    files = {
        "source.json": source,
        "environment.json": plan.get("environment") or details.get("env") or {},
        "experiment.json": {k: plan[k] for k in ("version", "hash", "target", "target_source_hashes", "authorization") if k in plan},
        "evidence.json": {"steps": evidence, "verification": details.get("verification"),
                          "unavailable_evidence": details.get("unavailable_evidence") or []},
        "changes.json": {
            "source": details.get("source_changes"),
            "recorded_fixes": [{k: fix.get(k) for k in ("kind", "change", "reason", "stage")}
                               for fix in details.get("fixes", []) if fix.get("kind") != "fact"],
        },
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            text = json.dumps(scrub(data), ensure_ascii=False, indent=2)
            archive.writestr(name, text.replace(str(workspace).replace("\\", "\\\\"), "[workspace]") if workspace else text)
        for name, data in exported_logs.items():
            archive.writestr(name, data)
        if run.report_md:
            text = clean_text(run.report_md)
            archive.writestr("report.md", text.replace(str(workspace), "[workspace]") if workspace else text)
    return stream.getvalue()
