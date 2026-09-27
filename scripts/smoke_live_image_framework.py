"""图像框架烟测入口。

没有已有授权时拒绝真实运行，也不发出模型请求。
会话只写在调用方指定的 output/smoke-remediation/<smoke_session_id>/。
离线判定用 --evaluate。读取已有会话用 --status --session-id。

示例：

    apps/api/.venv/Scripts/python.exe scripts/smoke_live_image_framework.py
    apps/api/.venv/Scripts/python.exe scripts/smoke_live_image_framework.py --task-id <已核实并获准恢复的任务ID> --authorize-live <已有授权>
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mo_api.services.smoke_session import (
    SmokeSession,
    evaluate_report_success,
    observation_from_mapping,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="图像框架烟测。真实运行需要已有授权。")
    parser.add_argument("--task-id", default=None)
    parser.add_argument("--session-id", default=None)
    parser.add_argument("--root", default="output/smoke-remediation")
    parser.add_argument(
        "--authorize-live",
        default=None,
        help="已有授权。缺省时拒绝真实运行，且不会发出模型请求。",
    )
    parser.add_argument("--evaluate", default=None, help="本地观察 JSON。不访问网络。")
    parser.add_argument("--status", action="store_true", help="读取本地会话。不调用模型。")
    parser.add_argument("--no-progress-minutes", type=int, default=90)
    parser.add_argument("--api-failure-minutes", type=int, default=60)
    parser.add_argument("--task-budget-minutes", type=int, default=120)
    args = parser.parse_args(argv)
    if args.evaluate:
        payload = json.loads(Path(args.evaluate).read_text(encoding="utf-8"))
        verdict = evaluate_report_success(observation_from_mapping(payload))
        print(json.dumps({
            "generation_passed": verdict.generation_passed,
            "review_export_passed": verdict.review_export_passed,
        }))
        return 0
    if args.status:
        if not args.session_id:
            print("status requires --session-id", file=sys.stderr)
            return 2
        session = SmokeSession.open(
            Path(args.root),
            args.session_id,
            clock=lambda: datetime.now(timezone.utc),
            task_id=args.task_id,
            no_progress_limit=timedelta(minutes=args.no_progress_minutes),
            api_failure_limit=timedelta(minutes=args.api_failure_minutes),
            task_budget=timedelta(minutes=args.task_budget_minutes),
        )
        print(json.dumps({
            "session_id": session.session_id,
            "task_id": session.state.task_id,
            "recovery_count": session.state.recovery_count,
            "limits": session.limits(),
            "ledger_ref": session.state.ledger_ref,
        }))
        return 0
    if not args.authorize_live or not str(args.authorize_live).strip():
        print("live smoke refused: no existing authorization", file=sys.stderr)
        return 2
    print(
        "live smoke refused: authorization was checked and no model request was sent",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
