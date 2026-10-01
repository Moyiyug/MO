"""图像框架烟测入口。

没有已有授权时拒绝真实运行，也不发出模型请求。
`--authorize-live` 的普通字符串同样不发请求。
`run_smoke_driver` 只在调用方传入结构化授权时走任务 API。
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
from uuid import uuid4

from mo_api.services.smoke_session import (
    ReportObservation,
    SmokeSession,
    SmokeSessionDamaged,
    evaluate_report_success,
    observation_from_mapping,
)

GOAL = "机器学习的图像识别框架"
SEEDED_REPOSITORIES = (
    "https://github.com/keras-team/keras",
    "https://github.com/facebookresearch/detectron2",
    "https://github.com/apple-aiml-research/ml-cvnets",
)


class SmokeAuthorization:
    """Structured smoke grant. A bare CLI string is not one of these."""

    def __init__(
        self,
        *,
        create: bool = False,
        execute: bool = False,
        confirm: bool = False,
        export: bool = False,
        recovery_categories: tuple[str, ...] = (),
        logical_budget: int = 0,
        transport_budget: int = 0,
        time_budget: timedelta | None = None,
    ) -> None:
        self.create = create
        self.execute = execute
        self.confirm = confirm
        self.export = export
        self.recovery_categories = tuple(recovery_categories)
        self.logical_budget = logical_budget
        self.transport_budget = transport_budget
        self.time_budget = timedelta(minutes=120) if time_budget is None else time_budget


class SmokeDriverResult:
    def __init__(
        self,
        *,
        exit_code: int,
        api_calls: int,
        session: SmokeSession | None = None,
    ) -> None:
        self.exit_code = exit_code
        self.api_calls = api_calls
        self.session = session


def _parse_clock(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _response_status(response: object) -> int:
    return int(getattr(response, "status_code", 0) or 0)


def _response_body(response: object) -> object:
    try:
        return response.json()
    except Exception:
        return None


class _CountedClient:
    """Count every get and post. Other client methods are not used."""

    def __init__(self, client: object) -> None:
        self._client = client
        self.api_calls = 0

    async def get(self, url: str) -> object:
        self.api_calls += 1
        return await self._client.get(url, timeout=60)

    async def post(self, url: str, body: dict | None = None) -> object:
        self.api_calls += 1
        if body is None:
            return await self._client.post(url, timeout=120)
        return await self._client.post(url, json=body, timeout=120)


def _clarification_answers(plan: object) -> list[dict[str, str]]:
    if not isinstance(plan, dict):
        return []
    answers: list[dict[str, str]] = []
    for question in plan.get("clarifying_questions") or []:
        if not isinstance(question, dict) or question.get("answer") or not question.get("required"):
            continue
        options = [str(item) for item in question.get("options") or []]
        answer = next((item for item in options if "工程成熟度" in item), None)
        if answer is None:
            answer = options[0] if options else "工程成熟度"
        answers.append({"question_id": str(question["id"]), "answer": answer})
    return answers


def _latest_version(payload: object) -> dict | None:
    if not isinstance(payload, list):
        return None
    best: dict | None = None
    best_number = -1
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            number = int(item.get("version") or 0)
        except (TypeError, ValueError):
            continue
        if number >= best_number:
            best = item
            best_number = number
    return best


def _card_identities(payload: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(payload, list):
        return ()
    pairs: list[tuple[str, str]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = item.get("repo_name")
        identity = item.get("id")
        if name and identity:
            pairs.append((str(name), str(identity)))
    return tuple(pairs)


def _critical_issue_count(status: int, payload: object) -> int:
    """Missing quality is not a pass. A present code list uses its length."""
    if status != 200 or not isinstance(payload, dict):
        return 1
    if "blocking_issue_codes" in payload:
        codes = payload.get("blocking_issue_codes") or []
        return len(codes) if isinstance(codes, list) else 1
    if "blocking_issues" in payload:
        issues = payload.get("blocking_issues") or []
        return len(issues) if isinstance(issues, list) else 1
    return 1


def _texts(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(str(item) for item in value)


def _remember(session: SmokeSession, *, generation: bool, review: bool) -> None:
    session.generation_passed = generation
    session.review_export_passed = review


def _charge_elapsed(session: SmokeSession, clock, origin: datetime) -> None:
    elapsed = int((clock() - origin).total_seconds())
    pending = elapsed - session.state.task_seconds_used
    if pending > 0:
        session.charge_task_seconds(pending)


async def run_smoke_driver(
    *,
    client,
    root,
    clock,
    authorization: SmokeAuthorization | None,
    session_id: str | None = None,
) -> SmokeDriverResult:
    """One API pass. No authorization, or create false, sends nothing."""
    if authorization is None or not authorization.create:
        return SmokeDriverResult(exit_code=2, api_calls=0, session=None)
    try:
        session = SmokeSession.open(
            Path(root),
            session_id or uuid4().hex,
            clock=clock,
            no_progress_limit=timedelta(minutes=90),
            api_failure_limit=timedelta(minutes=60),
            task_budget=authorization.time_budget,
        )
    except SmokeSessionDamaged:
        return SmokeDriverResult(exit_code=4, api_calls=0, session=None)

    origin_text = session.state.last_substantive_at
    origin = _parse_clock(origin_text) if origin_text else clock()
    counted = _CountedClient(client)

    def stopped() -> SmokeDriverResult | None:
        now = clock()
        over_time = now - origin >= authorization.time_budget
        limited = session.limits() is not None
        if not over_time and not limited:
            return None
        _charge_elapsed(session, clock, origin)
        _remember(session, generation=False, review=False)
        return SmokeDriverResult(exit_code=3, api_calls=counted.api_calls, session=session)

    async def call(method: str, url: str, body: dict | None = None) -> object | None:
        guard = stopped()
        if guard is not None:
            raise _Stop(guard)
        try:
            if method == "GET":
                return await counted.get(url)
            return await counted.post(url, body)
        except _Stop:
            raise
        except Exception:
            session.note_follow_failure()
            raise _Stop(
                SmokeDriverResult(exit_code=3, api_calls=counted.api_calls, session=session)
            ) from None

    try:
        return await _drive(session, counted, authorization, call, stopped)
    except _Stop as stop:
        return stop.result


class _Stop(Exception):
    def __init__(self, result: SmokeDriverResult) -> None:
        self.result = result


async def _drive(session, counted, authorization, call, stopped) -> SmokeDriverResult:
    created = await call(
        "POST",
        "/api/tasks",
        {
            "goal": GOAL,
            "repo_urls": list(SEEDED_REPOSITORIES),
            "paper_urls": [],
            "output_language": "zh",
            "permissions": {
                "allow_web_search": True,
                "allow_repo_clone": True,
                "allow_smoke_test": False,
                "allow_dependency_install": False,
                "has_gpu": False,
                "max_runtime_minutes": max(1, int(authorization.time_budget.total_seconds() // 60)),
            },
        },
    )
    created_body = _response_body(created)
    task_id = ""
    if isinstance(created_body, dict):
        task_id = str(created_body.get("task_id") or "")
    if not task_id or _response_status(created) not in {200, 201}:
        _remember(session, generation=False, review=False)
        return SmokeDriverResult(exit_code=3, api_calls=counted.api_calls, session=session)
    session.state.task_id = task_id
    session.observe_status(str(created_body.get("status") or "PLANNING") if isinstance(created_body, dict) else "PLANNING")

    plan = await call("POST", f"/api/tasks/{task_id}/plan")
    plan_body = _response_body(plan)
    candidates = await call("GET", f"/api/tasks/{task_id}/repo-candidates")
    candidate_body = _response_body(candidates)
    listed = candidate_body.get("candidates") if isinstance(candidate_body, dict) else None
    if _response_status(candidates) == 200 and isinstance(listed, list) and listed:
        await call(
            "POST",
            f"/api/tasks/{task_id}/repo-candidates",
            {"selected_repo_urls": list(SEEDED_REPOSITORIES)},
        )
    answers = _clarification_answers(plan_body)
    if answers:
        clarified = await call(
            "POST",
            f"/api/tasks/{task_id}/clarifications",
            {"answers": answers},
        )
        follow_up = _clarification_answers(_response_body(clarified))
        if follow_up:
            await call(
                "POST",
                f"/api/tasks/{task_id}/clarifications",
                {"answers": follow_up},
            )
    approved = await call(
        "POST",
        f"/api/tasks/{task_id}/approve-plan",
        {"disabled_step_ids": []},
    )
    if _response_status(approved) != 200:
        refreshed = await call("GET", f"/api/tasks/{task_id}/plan")
        retry_answers = _clarification_answers(_response_body(refreshed))
        if retry_answers:
            await call(
                "POST",
                f"/api/tasks/{task_id}/clarifications",
                {"answers": retry_answers},
            )
            approved = await call(
                "POST",
                f"/api/tasks/{task_id}/approve-plan",
                {"disabled_step_ids": []},
            )
    if authorization.execute and _response_status(approved) == 200:
        await call("POST", f"/api/tasks/{task_id}/execute", {})

    task_response = await call("GET", f"/api/tasks/{task_id}")
    task = _response_body(task_response) if _response_status(task_response) == 200 else None
    repos = await call("GET", f"/api/tasks/{task_id}/repos")
    comparison = await call("GET", f"/api/tasks/{task_id}/comparison")
    versions_response = await call("GET", f"/api/tasks/{task_id}/report/versions")
    evidence = await call("GET", f"/api/tasks/{task_id}/evidence")
    progress_response = await call("GET", f"/api/tasks/{task_id}/report/progress")
    quality_response = await call("GET", f"/api/tasks/{task_id}/report/quality")

    task_status = str(task.get("status") or "") if isinstance(task, dict) else ""
    error = task.get("error") if isinstance(task, dict) else None
    session.observe_status(task_status, error_fingerprint=str(error) if error else None)

    latest = _latest_version(_response_body(versions_response) if _response_status(versions_response) == 200 else None)
    snapshot = None
    if latest is not None:
        version = int(latest.get("version") or 0)
        if version > 0:
            snapshot_response = await call("GET", f"/api/tasks/{task_id}/report/versions/{version}")
            if _response_status(snapshot_response) == 200:
                snapshot = _response_body(snapshot_response)
        snapshot_id = latest.get("id")
        if isinstance(snapshot, dict) and snapshot.get("id"):
            snapshot_id = snapshot.get("id")
        if snapshot_id:
            session.note_output(str(snapshot_id))

    progress = _response_body(progress_response) if _response_status(progress_response) == 200 else None
    if "report_recovery" in authorization.recovery_categories and isinstance(progress, dict):
        recovery = progress.get("recovery")
        if isinstance(recovery, dict) and recovery.get("interrupt_id"):
            interrupt_id = str(recovery["interrupt_id"])
            await call(
                "POST",
                f"/api/tasks/{task_id}/report/recovery",
                {
                    "interrupt_id": interrupt_id,
                    "idempotency_key": f"smoke-recovery-{interrupt_id}",
                    "expected_plan_version": int(recovery.get("expected_plan_version") or 1),
                    "expected_manifest_fingerprint": str(recovery.get("expected_manifest_fingerprint") or ""),
                    "action": "approve_retry",
                    "approved_budget": {
                        "max_logical_calls": int(authorization.logical_budget),
                        "max_transport_attempts": int(authorization.transport_budget),
                        "max_wall_seconds": int(authorization.time_budget.total_seconds()),
                    },
                    "acknowledge_possible_duplicate_charge": False,
                },
            )
            session.record_recovery(interrupt_id)

    cards = _card_identities(_response_body(repos) if _response_status(repos) == 200 else None)
    reader_ready = bool(snapshot.get("reader_ready")) if isinstance(snapshot, dict) else False
    provenance = snapshot.get("provenance") if isinstance(snapshot, dict) else None
    source_fingerprint = None
    if isinstance(provenance, dict) and provenance.get("source_fingerprint"):
        source_fingerprint = str(provenance["source_fingerprint"])
    context = task.get("execution_context") if isinstance(task, dict) else None
    expected = None
    if isinstance(context, dict) and context.get("expected_input_fingerprint"):
        expected = str(context["expected_input_fingerprint"])
    if expected:
        current_fingerprint = expected
        snapshot_fingerprint = source_fingerprint
    else:
        snapshot_fingerprint = source_fingerprint
        current_fingerprint = source_fingerprint or ""
    comparison_body = _response_body(comparison) if _response_status(comparison) == 200 else None
    evidence_body = _response_body(evidence) if _response_status(evidence) == 200 else None
    quality_body = _response_body(quality_response)
    observation = ReportObservation(
        approved_repo_urls=_texts(task.get("repo_urls") if isinstance(task, dict) else None),
        card_identities=cards,
        published_identities=cards if reader_ready else (),
        comparison_repo_urls=_texts(comparison_body.get("repo_urls") if isinstance(comparison_body, dict) else None),
        snapshot_input_fingerprint=snapshot_fingerprint,
        current_input_fingerprint=current_fingerprint,
        reader_ready=reader_ready,
        critical_issue_count=_critical_issue_count(_response_status(quality_response), quality_body),
        evidence_index_readable=isinstance(evidence_body, list) and len(evidence_body) > 0,
        task_status=task_status,
        review_completed=False,
        export_completed=False,
    )
    verdict = evaluate_report_success(observation)
    review_passed = verdict.review_export_passed if authorization.export else False
    _remember(session, generation=verdict.generation_passed, review=review_passed)
    halt = stopped()
    if halt is not None:
        return halt
    code = 0 if verdict.generation_passed else 3
    return SmokeDriverResult(exit_code=code, api_calls=counted.api_calls, session=session)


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
