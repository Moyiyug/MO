"""Stage the Windows experiment-reliability sources and an unapproved journey manifest."""

from __future__ import annotations

import argparse
import json
import stat
import sys
from pathlib import Path

if __package__:
    from .experiment_eval_journeys import load_journeys
    from .run_experiment_eval import API_ROOT, ROOT
else:
    from experiment_eval_journeys import load_journeys
    from run_experiment_eval import API_ROOT, ROOT


_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "experiment_reliability" / "repro"
_FILES = ("README.md", "fault_install.py", "slow_target.py", "target.py")
_MANIFEST = "repro-targets.windows.draft.json"
_OUTPUT = ROOT / "output"


def _action(name: str, **fields) -> dict:
    return {"action": name, **fields}


def _journeys(source: Path, digest: str) -> list[dict]:
    fixed = {
        "kind": "test_suite",
        "description": "Fixed four-sample CPU target",
        "source_ref": "README.md",
        "source_files": ["README.md", "target.py"],
        "argv": ["python", "target.py"],
        "stdout_regex": "^sample_count=4$",
        "metrics": [{"name": "sample_count", "value": 4}],
    }
    start = [_action("approve"), _action("execute")]
    done = [_action("wait", status="done"), _action("evidence")]
    wait_for_user = _action("wait", status="needs_user")
    installer = [*start, wait_for_user, _action("install-fault"), _action("answers")]
    installer_notes = (
        "仅在本机隔离验收服务确认启用安装故障注入时提交已审查的参数数组 "
        "uv --offline --no-config pip install --no-index mo-fixture==1.0。"
        "评审者核对注入和命令后决定审批。恢复新计划批准并显式执行时，只运行固定目标并生成报告。"
    )

    def journey(identifier: str, kind: str, actions: list[dict], **fields) -> dict:
        return {
            "id": f"windows-{identifier}",
            "journey": kind,
            "source_path": str(source),
            "source_manifest_hash": digest,
            "approved_plan_hashes": [],
            "expected_artifacts": ["report"],
            "target": fixed,
            "actions": actions,
            **fields,
        }

    def restart(before: str, after: str | None = None) -> dict:
        return _action("restart", before_status=before, status=after or before)

    fault = {"fault_origin": "injected", "fault_description": "Local launch-boundary installer fault fixture",
             "notes": installer_notes}
    return [
        journey("normal", "normal", [*start, *done]),
        journey("uv-alias", "uv-alias", [*start, wait_for_user, _action("revise-environment"), *start, *done],
                notes="先探测本机已有 uv 管理的 Windows 版本别名。经单次审批使用 uv --offline --no-config venv "
                      "--no-python-downloads --python <已探测别名> .venv。无需安装依赖。创建后请暂停等待修订环境。"
                      "新版计划批准并显式执行时，只运行固定目标并生成报告。"),
        journey("install-safe-stop", "install-recovery", [*installer, _action("safe-stop")],
                expected_artifacts=[], **fault),
        journey("install-cancel-recover", "install-recovery",
                [*installer, _action("wait-install-running"), _action("cancel"), _action("recover"), *start, *done],
                **fault),
        journey("restart-boundaries", "restart",
                [restart("awaiting_approval"), start[0], restart("approved"), start[1], done[0],
                 restart("done"), done[1]]),
        journey("restart-unknown", "restart",
                [*start, _action("wait-command-running"), restart("running", "interrupted"),
                 _action("recover"), *start, *done],
                notes="目标会持续 30 秒。命令输出后按手册停止隔离服务，等待租约过期，再重启并复核。",
                target={**fixed, "source_files": [*fixed["source_files"], "slow_target.py"],
                        "argv": ["python", "-u", "slow_target.py"]}),
    ]


def _stage_source(root: Path) -> Path:
    from mo_api.repro.sources import _local_root, _reject_link

    fixtures = root / "fixtures"
    fixtures.mkdir(exist_ok=True)
    _local_root(fixtures)
    source = fixtures / "windows-repro-task8"
    source.mkdir(exist_ok=True)
    _local_root(source)
    if {item.name for item in source.iterdir()} - set(_FILES):
        raise ValueError("staged fixture differs from its reviewed file list")
    for name in _FILES:
        target = source / name
        expected = (_FIXTURE / name).read_bytes()
        try:
            info = target.lstat()
        except FileNotFoundError:
            with target.open("xb") as handle:
                handle.write(expected)
        else:
            _reject_link(info)
            if not stat.S_ISREG(info.st_mode) or target.read_bytes() != expected:
                raise ValueError(f"staged fixture differs from its reviewed source: {name}")
    return source


def prepare(root: Path) -> dict:
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))
    from mo_api.repro.sources import SourceStore, _reject_link

    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    source = _stage_source(root)
    digest = SourceStore(root / ".fixture-preview").preview(source)["manifest_hash"]
    manifest = root / _MANIFEST
    try:
        info = manifest.lstat()
    except FileNotFoundError:
        with manifest.open("x", encoding="utf-8") as handle:
            json.dump({"journeys": _journeys(source, digest)}, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    else:
        _reject_link(info)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("the existing manifest is not a regular file")
    journeys = load_journeys(manifest, out=root / "after")
    if any(Path(case["source_path"]) != source or case["source_manifest_hash"] != digest for case in journeys):
        raise ValueError("the existing manifest has different sources; use a new evaluation directory")
    return {"manifest": manifest, "source": source, "source_manifest_hash": digest}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, default=_OUTPUT / "experiment-reliability-2026-11-12")
    args = parser.parse_args(argv)
    root = args.run_root.resolve()
    if root == _OUTPUT or not root.is_relative_to(_OUTPUT):
        parser.error("--run-root must be a new or existing directory below the ignored project output")
    try:
        package = prepare(root)
    except (OSError, ValueError) as exc:
        print(f"fixture preparation stopped: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(package, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
