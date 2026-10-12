"""图像框架烟测入口。

没有签名授权文件时拒绝真实运行，也不发出模型请求。
`authorize` 逐项确认后写入签名文件。密钥只来自环境变量 MO_SMOKE_AUTH_KEY。
`run --authorization <file>` 校验通过后才调用 run_smoke_driver。
`--authorize-live` 的普通字符串同样不发请求。
`run_smoke_driver` 只在调用方传入结构化授权时走任务 API。
会话只写在调用方指定的 output/smoke-remediation/<smoke_session_id>/。
离线判定用 --evaluate。读取已有会话用 --status --session-id。
第一次真实运行需要用户另行批准。

示例：

    apps/api/.venv/Scripts/python.exe scripts/smoke_live_image_framework.py authorize --issued-by <name>
    apps/api/.venv/Scripts/python.exe scripts/smoke_live_image_framework.py run --authorization <file>
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

# Run from any cwd without PYTHONPATH: make apps/api importable like the
# other scripts/ entry points (live_repo_discovery.py, verify_paperqa_e2e.py).
_API_ROOT = Path(__file__).resolve().parent.parent / "apps" / "api"
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from mo_api.services.smoke_session import (  # noqa: E402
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

    async def get(self, url: str, timeout: float = 60) -> object:
        self.api_calls += 1
        return await self._client.get(url, timeout=timeout)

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


def _artifact_input_fingerprint(payload: object) -> str | None:
    """Compare independently read artifact identities, never recovery hashes."""
    required = {"research_brief", "research_landscape", "evidence_map", "method_assessment", "experiment_plan", "decision_memo"}
    if not isinstance(payload, list) or len(payload) != len(required):
        return None
    rows = []
    for row in payload:
        if not isinstance(row, dict) or not row.get("artifact_id"):
            return None
        version = row.get("version")
        if not isinstance(version, int) or version < 1:
            return None
        rows.append((str(row.get("artifact_type")), str(row["artifact_id"]), version))
    if {row[0] for row in rows} != required:
        return None
    return "sha256:" + hashlib.sha256(json.dumps(sorted(rows), separators=(",", ":")).encode()).hexdigest()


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


_POLLING_STATUSES = {"PLANNING", "PLAN_APPROVED", "EXECUTING"}


def _answer_key(answers: list[dict[str, str]]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((str(item["question_id"]), str(item["answer"])) for item in answers))


async def run_smoke_driver(
    *,
    client,
    root,
    clock,
    authorization: SmokeAuthorization | None,
    session_id: str | None = None,
) -> SmokeDriverResult:
    """Follow one authorized task until it stops. No authorization sends nothing."""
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

    started = clock()
    counted = _CountedClient(client)
    charged = 0

    def charge_invocation() -> None:
        nonlocal charged
        elapsed = int((clock() - started).total_seconds())
        pending = elapsed - charged
        if pending > 0:
            session.charge_task_seconds(pending)
            charged += pending

    def stopped() -> SmokeDriverResult | None:
        charge_invocation()
        limited = session.limits()
        charge_invocation()
        if limited is None:
            limited = session.limits()
        if limited is None:
            return None
        _remember(session, generation=False, review=False)
        return SmokeDriverResult(exit_code=3, api_calls=counted.api_calls, session=session)

    async def call(method: str, url: str, body: dict | None = None) -> object | None:
        guard = stopped()
        if guard is not None:
            raise _Stop(guard)
        try:
            if method == "GET":
                response = await counted.get(url)
            else:
                response = await counted.post(url, body)
        except _Stop:
            raise
        except Exception:
            session.note_api_down()
            if session.limits() == "api_failure_limit":
                raise _Stop(
                    SmokeDriverResult(exit_code=3, api_calls=counted.api_calls, session=session)
                ) from None
            return None
        session.note_api_up()
        return response

    try:
        return await _drive(session, counted, authorization, call, stopped, clock)
    except _Stop as stop:
        return stop.result


class _Stop(Exception):
    def __init__(self, result: SmokeDriverResult) -> None:
        self.result = result


async def _drive(session, counted, authorization, call, stopped, clock) -> SmokeDriverResult:
    session.remember_grant(
        create=authorization.create,
        execute=authorization.execute,
        confirm=authorization.confirm,
        export=authorization.export,
        recovery_categories=authorization.recovery_categories,
        logical_budget=authorization.logical_budget,
        transport_budget=authorization.transport_budget,
    )
    seen_task_seq = session.state.task_event_seq
    posted_answers: set[tuple[tuple[str, str], ...]] = set()
    stalled: dict[str, object] = {"key": None, "clock": None, "count": 0}

    def finish(code: int, *, generation: bool, review: bool) -> SmokeDriverResult:
        if seen_task_seq > session.state.task_event_seq:
            session.advance_task_event_seq(seen_task_seq)
        _remember(session, generation=generation, review=review)
        return SmokeDriverResult(exit_code=code, api_calls=counted.api_calls, session=session)

    def note_stall(key: object) -> bool:
        now = clock()
        if stalled["key"] == key and stalled["clock"] == now:
            stalled["count"] = int(stalled["count"]) + 1
        else:
            stalled["key"] = key
            stalled["clock"] = now
            stalled["count"] = 1
        return int(stalled["count"]) >= 2

    async def until(method: str, url: str, body: dict | None = None) -> object | None:
        while True:
            response = await call(method, url, body)
            if response is not None:
                return response
            if note_stall(("transport", method, url)):
                return None

    async def post_clarifications(answers: list[dict[str, str]]) -> object | None:
        if not answers:
            return None
        key = _answer_key(answers)
        if key in posted_answers:
            return "duplicate"
        posted_answers.add(key)
        return await until(
            "POST",
            f"/api/tasks/{task_id}/clarifications",
            {"answers": answers},
        )

    async def pull_events(task_id: str) -> None:
        nonlocal seen_task_seq
        guard = stopped()
        if guard is not None:
            raise _Stop(guard)
        url = f"/api/tasks/{task_id}/events?since={session.state.task_event_seq}"
        try:
            response = await asyncio.wait_for(counted.get(url, timeout=1), timeout=1)
        except Exception:
            return
        headers = getattr(response, "headers", None)
        content_type = ""
        getter = getattr(headers, "get", None)
        if callable(getter):
            content_type = str(getter("content-type", "") or "")
        if "event-stream" in content_type.lower():
            return
        reader = getattr(response, "json", None)
        if not callable(reader):
            return
        try:
            body = reader()
        except Exception:
            return
        if not isinstance(body, dict) or not isinstance(body.get("events"), list):
            return
        session.note_api_up()
        for item in body["events"]:
            if not isinstance(item, dict) or item.get("seq") is None:
                continue
            try:
                seq = int(item["seq"])
            except (TypeError, ValueError):
                continue
            if seq > seen_task_seq:
                seen_task_seq = seq
        if seen_task_seq > session.state.task_event_seq:
            session.advance_task_event_seq(seen_task_seq)

    task_id = str(session.state.task_id or "")
    resuming = bool(task_id)
    if not task_id:
        created_body: object = None
        while not task_id:
            created = await until(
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
                        "max_runtime_minutes": max(
                            1, int(authorization.time_budget.total_seconds() // 60)
                        ),
                    },
                },
            )
            if created is None:
                return finish(3, generation=False, review=False)
            created_body = _response_body(created)
            if isinstance(created_body, dict):
                task_id = str(created_body.get("task_id") or "")
            if task_id and _response_status(created) in {200, 201}:
                break
            return finish(3, generation=False, review=False)
        session.state.task_id = task_id
        created_status = "PLANNING"
        if isinstance(created_body, dict) and created_body.get("status"):
            created_status = str(created_body.get("status"))
        session.observe_status(created_status)

    if not resuming:
        plan = await until("POST", f"/api/tasks/{task_id}/plan")
        if plan is None:
            return finish(3, generation=False, review=False)
        plan_body = _response_body(plan)
        candidates = await until("GET", f"/api/tasks/{task_id}/repo-candidates")
        candidate_body = _response_body(candidates) if candidates is not None else None
        listed = candidate_body.get("candidates") if isinstance(candidate_body, dict) else None
        if candidates is not None and _response_status(candidates) == 200 and isinstance(listed, list) and listed:
            await until(
                "POST",
                f"/api/tasks/{task_id}/repo-candidates",
                {"selected_repo_urls": list(SEEDED_REPOSITORIES)},
            )
        clarified = await post_clarifications(_clarification_answers(plan_body))
        if clarified == "duplicate":
            return finish(3, generation=False, review=False)
        if clarified is not None:
            follow = await post_clarifications(_clarification_answers(_response_body(clarified)))
            if follow == "duplicate":
                return finish(3, generation=False, review=False)
        approved = await until(
            "POST",
            f"/api/tasks/{task_id}/approve-plan",
            {"disabled_step_ids": []},
        )
        if approved is None:
            return finish(3, generation=False, review=False)
        if _response_status(approved) != 200:
            refreshed = await until("GET", f"/api/tasks/{task_id}/plan")
            if refreshed is None:
                return finish(3, generation=False, review=False)
            retry = await post_clarifications(_clarification_answers(_response_body(refreshed)))
            if retry == "duplicate":
                return finish(3, generation=False, review=False)
            if retry is not None:
                approved = await until(
                    "POST",
                    f"/api/tasks/{task_id}/approve-plan",
                    {"disabled_step_ids": []},
                )
                if approved is None:
                    return finish(3, generation=False, review=False)
        if authorization.execute and approved is not None and _response_status(approved) == 200:
            first_execute = await until("POST", f"/api/tasks/{task_id}/execute", {})
            if first_execute is None:
                return finish(3, generation=False, review=False)

    while True:
        task_response = await until("GET", f"/api/tasks/{task_id}")
        if task_response is None:
            return finish(3, generation=False, review=False)
        task = _response_body(task_response) if _response_status(task_response) == 200 else None
        task_status = str(task.get("status") or "") if isinstance(task, dict) else ""
        error = task.get("error") if isinstance(task, dict) else None
        fingerprint = str(error) if error else None
        if fingerprint and "unknown" in fingerprint.casefold():
            try:
                session.reconcile(task_id=task_id, unknown_paid=True)
            except SmokeSessionDamaged:
                return finish(4, generation=False, review=False)
        session.observe_status(task_status, error_fingerprint=fingerprint)
        approved_urls = _texts(task.get("repo_urls") if isinstance(task, dict) else None)
        if approved_urls:
            session.remember_approved_repos(approved_urls)

        repos = await until("GET", f"/api/tasks/{task_id}/repos")
        comparison = await until("GET", f"/api/tasks/{task_id}/comparison")
        versions_response = await until("GET", f"/api/tasks/{task_id}/report/versions")
        evidence = await until("GET", f"/api/tasks/{task_id}/evidence")
        progress_response = await until("GET", f"/api/tasks/{task_id}/report/progress")
        quality_response = await until("GET", f"/api/tasks/{task_id}/report/quality")
        await pull_events(task_id)

        versions_body = (
            _response_body(versions_response) if versions_response is not None and _response_status(versions_response) == 200 else None
        )
        latest = _latest_version(versions_body)
        snapshot = None
        snapshot_id = None
        if latest is not None:
            version = int(latest.get("version") or 0)
            if version > 0:
                snapshot_response = await until(
                    "GET", f"/api/tasks/{task_id}/report/versions/{version}"
                )
                if snapshot_response is not None and _response_status(snapshot_response) == 200:
                    snapshot = _response_body(snapshot_response)
            if latest.get("id"):
                snapshot_id = str(latest.get("id"))
            if isinstance(snapshot, dict) and snapshot.get("id"):
                snapshot_id = str(snapshot.get("id"))
            if snapshot_id:
                session.note_output(snapshot_id)

        progress = (
            _response_body(progress_response)
            if progress_response is not None and _response_status(progress_response) == 200
            else None
        )
        recovery_result = await _maybe_recover(
            session,
            authorization,
            until,
            task_id,
            progress,
            finish,
        )
        if recovery_result is True:
            # Approval + execute changed the task; the status above is stale.
            continue
        if recovery_result is not None:
            return recovery_result

        cards = _card_identities(
            _response_body(repos) if repos is not None and _response_status(repos) == 200 else None
        )
        reader_ready = bool(snapshot.get("reader_ready")) if isinstance(snapshot, dict) else False
        provenance = snapshot.get("provenance") if isinstance(snapshot, dict) else None
        source_fingerprint = None
        if isinstance(provenance, dict) and provenance.get("source_fingerprint"):
            source_fingerprint = str(provenance["source_fingerprint"])
        # Snapshot provenance hashes include generated prose. Execute-context
        # hashes identify approvals. Neither is the current artifact-set hash.
        current_fingerprint = ""
        snapshot_fingerprint = None
        if isinstance(snapshot, dict) and source_fingerprint:
            artifact_response = await until("GET", f"/api/tasks/{task_id}/artifacts")
            if _response_status(artifact_response) == 200:
                current_fingerprint = _artifact_input_fingerprint(_response_body(artifact_response)) or ""
                snapshot_fingerprint = _artifact_input_fingerprint(snapshot.get("artifact_references"))
        comparison_body = (
            _response_body(comparison)
            if comparison is not None and _response_status(comparison) == 200
            else None
        )
        evidence_body = None
        if reader_ready and latest is not None:
            index_response = await until("GET", f"/api/tasks/{task_id}/report/versions/{int(latest['version'])}/evidence-index")
            if _response_status(index_response) == 200:
                evidence_body = _response_body(index_response)
        index_readable = (
            _response_status(evidence) == 200
            and isinstance(_response_body(evidence), list) and bool(_response_body(evidence))
            and isinstance(evidence_body, dict)
            and evidence_body.get("task_id") == task_id
            and evidence_body.get("snapshot_id") == snapshot_id
            and evidence_body.get("report_version") == int(latest["version"])
            and isinstance(evidence_body.get("items"), list) and bool(evidence_body["items"])
            and evidence_body.get("unresolved_references") == []
        )
        quality_body = _response_body(quality_response) if quality_response is not None else None
        observation = ReportObservation(
            approved_repo_urls=approved_urls,
            card_identities=cards,
            published_identities=cards if reader_ready else (),
            comparison_repo_urls=_texts(
                comparison_body.get("repo_urls") if isinstance(comparison_body, dict) else None
            ),
            snapshot_input_fingerprint=snapshot_fingerprint,
            current_input_fingerprint=current_fingerprint,
            reader_ready=reader_ready,
            critical_issue_count=_critical_issue_count(
                _response_status(quality_response) if quality_response is not None else 0,
                quality_body,
            ),
            evidence_index_readable=index_readable,
            task_status=task_status,
            review_completed=False,
            export_completed=False,
        )
        verdict = evaluate_report_success(observation)
        review_passed = verdict.review_export_passed if authorization.export else False
        if session.limits() is not None:
            return finish(3, generation=False, review=False)
        if verdict.generation_passed:
            confirmed = task_status == "DONE"
            if authorization.confirm and not confirmed:
                if task_status == "REPORT_DRAFT":
                    reviewed = await until("POST", f"/api/tasks/{task_id}/generate-report")
                    if _response_status(reviewed) != 200:
                        return finish(3, generation=True, review=False)
                confirmation = await until(
                    "POST", f"/api/tasks/{task_id}/confirm-report",
                    {"snapshot_version": int(latest["version"])},
                )
                body = _response_body(confirmation)
                confirmed = (
                    _response_status(confirmation) == 200
                    and isinstance(body, dict) and body.get("status") == "DONE"
                )
                if not confirmed:
                    return finish(3, generation=True, review=False)
            exported = False
            if authorization.export:
                response = await until("POST", f"/api/tasks/{task_id}/export")
                markdown = getattr(response, "text", "")
                exported = _response_status(response) == 200 and isinstance(markdown, str) and bool(markdown.strip())
                if not exported:
                    return finish(3, generation=True, review=False)
                (session.directory / "report.md").write_text(markdown, encoding="utf-8")
            return finish(0, generation=True, review=confirmed and exported)
        if verdict.generation_passed or task_status not in _POLLING_STATUSES:
            return finish(
                0 if verdict.generation_passed else 3,
                generation=verdict.generation_passed,
                review=review_passed,
            )
        if note_stall((task_status, fingerprint, snapshot_id)):
            return finish(3, generation=False, review=False)


async def _maybe_recover(session, authorization, until, task_id: str, progress, finish):
    if "report_recovery" not in authorization.recovery_categories or not isinstance(progress, dict):
        return None
    recovery = progress.get("recovery")
    if not isinstance(recovery, dict) or not recovery.get("interrupt_id"):
        return None
    interrupt_id = str(recovery["interrupt_id"])
    if interrupt_id in session.state.handled_interrupt_ids:
        return None
    if session.state.recovery_count:
        # A grant is a total ceiling, not a fresh allowance for each failure.
        # Another boundary needs investigation and a grant for the remaining
        # budget; restarting this session must not multiply the original grant.
        return finish(3, generation=False, review=False)
    idempotency_key = f"smoke-recovery-{interrupt_id}"
    response = await until(
        "POST",
        f"/api/tasks/{task_id}/report/recovery",
        {
            "interrupt_id": interrupt_id,
            "idempotency_key": idempotency_key,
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
    if response is None:
        return finish(3, generation=False, review=False)
    status = _response_status(response)
    if status == 422:
        return finish(3, generation=False, review=False)
    if status != 200:
        return None
    body = _response_body(response)
    context = body.get("execution_context") if isinstance(body, dict) else None
    if not isinstance(context, dict):
        return finish(3, generation=False, review=False)
    follow = await until(
        "POST",
        f"/api/tasks/{task_id}/execute",
        {
            "idempotency_key": str(context.get("idempotency_key") or idempotency_key),
            "interrupt_id": str(context.get("interrupt_id") or interrupt_id),
            "expected_plan_version": context.get("expected_plan_version"),
            "expected_input_fingerprint": context.get("expected_input_fingerprint"),
        },
    )
    if follow is None or _response_status(follow) != 200:
        return finish(3, generation=False, review=False)
    session.record_recovery(interrupt_id)
    return True


_AUTHORIZE_PROMPTS = (
    "创建任务：允许。输入 yes 确认",
    "执行：允许。输入 yes 确认",
    "恢复类别：report_recovery。输入 yes 确认",
    "逻辑调用上限：2。输入 yes 确认",
    "传输调用上限：2。输入 yes 确认",
    "时间上限（分钟）：30。输入 yes 确认",
    "有效期：60 分钟（最多 24 小时）。输入 yes 确认",
    "费用说明：真实运行需要另行批准。输入 yes 确认",
)


def _authorize(issued_by: str, root: str) -> int:
    from mo_api.services.smoke_authorization import SmokeAuthorizationFile, new_nonce, sign

    for prompt in _AUTHORIZE_PROMPTS:
        if input(prompt).strip() != "yes":
            print("authorization refused", file=sys.stderr)
            return 2
    now = datetime.now(timezone.utc)
    nonce = new_nonce()
    signed = sign(
        SmokeAuthorizationFile(
            issued_by=issued_by,
            issued_at=now,
            expires_at=now + timedelta(minutes=60),
            nonce=nonce,
            create=True,
            execute=True,
            recovery_categories=["report_recovery"],
            logical_budget=2,
            transport_budget=2,
            time_budget_minutes=30,
            max_cost_note="真实运行需要另行批准",
        )
    )
    path = Path(root) / "authorizations" / f"{nonce}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(signed.model_dump_json(), encoding="utf-8")
    print(path)
    print(signed.expires_at.isoformat())
    return 0


def _used_nonces(root: str) -> Path:
    return Path(root) / "used-nonces.txt"


def _run(authorization: str, api_base: str, root: str) -> int:
    from mo_api.services.smoke_authorization import (
        SmokeAuthorizationError,
        consume_nonce,
        load_and_verify,
        to_runtime,
    )

    used = _used_nonces(root)
    try:
        data = load_and_verify(
            Path(authorization),
            now=datetime.now(timezone.utc),
            used_nonces=used,
        )
    except SmokeAuthorizationError as exc:
        print(exc.code, file=sys.stderr)
        return 2
    # run_smoke_driver has no task id argument, so a scoped file cannot run.
    if data.task_scope != "new":
        print("task_scope must be new", file=sys.stderr)
        return 2
    consume_nonce(data, used)
    import httpx

    async def _drive() -> int:
        async with httpx.AsyncClient(base_url=api_base, timeout=120) as client:
            result = await run_smoke_driver(
                client=client,
                root=root,
                clock=lambda: datetime.now(timezone.utc),
                authorization=SmokeAuthorization(**to_runtime(data)),
            )
        return int(result.exit_code)

    return asyncio.run(_drive())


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
    commands = parser.add_subparsers(dest="command")
    authorize = commands.add_parser("authorize")
    authorize.add_argument("--issued-by", required=True)
    authorize.add_argument("--root", default="output/smoke-remediation")
    run = commands.add_parser("run")
    run.add_argument("--authorization", required=True)
    run.add_argument("--api-base", default="http://127.0.0.1:8000")
    run.add_argument("--root", default="output/smoke-remediation")
    args = parser.parse_args(argv)
    if args.command == "authorize":
        return _authorize(args.issued_by, args.root)
    if args.command == "run":
        return _run(args.authorization, args.api_base, args.root)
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
        "live smoke refused: use the \"authorize\" subcommand to create a signed "
        "authorization file; no model request was sent",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
