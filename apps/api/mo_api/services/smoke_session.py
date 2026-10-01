"""Durable smoke-session bookkeeping. It does not replace task state."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from uuid import uuid4


SCHEMA_VERSION = 1
NO_PROGRESS_LIMIT = timedelta(minutes=90)
API_FAILURE_LIMIT = timedelta(minutes=60)
TASK_BUDGET = timedelta(minutes=120)
ISSUES_LEDGER = "docs/maintenance/smoke-remediation/issues.json"
_SECRET_TEXT = ("api_key", "api-key", "bearer ", "sk-", "token=")


class SmokeSessionDamaged(RuntimeError):
    """The session log cannot be rebuilt. The recorded budget stays where it is."""


@dataclass
class SuccessVerdict:
    generation_passed: bool
    review_export_passed: bool


@dataclass
class ReportObservation:
    approved_repo_urls: tuple[str, ...]
    card_identities: tuple[tuple[str, str], ...]
    published_identities: tuple[tuple[str, str], ...]
    comparison_repo_urls: tuple[str, ...]
    snapshot_input_fingerprint: str | None
    current_input_fingerprint: str
    reader_ready: bool
    critical_issue_count: int
    evidence_index_readable: bool
    task_status: str
    review_completed: bool = False
    export_completed: bool = False
    conclusion_status: str | None = None
    limited_report: bool = False


def _conclusion_is_honest(observation: ReportObservation) -> bool:
    """A limited report names its ceiling. It cannot be labeled supported."""
    if not observation.limited_report:
        return True
    return observation.conclusion_status in {"conditional", "insufficient"}


def evaluate_report_success(observation: ReportObservation) -> SuccessVerdict:
    """REPORT_DRAFT alone is not a passed report."""
    approved = tuple(observation.approved_repo_urls)
    generation_passed = (
        len(approved) == 3
        and len(set(approved)) == 3
        and set(observation.card_identities) == set(observation.published_identities)
        and len(observation.card_identities) == 3
        and set(observation.comparison_repo_urls) == set(approved)
        and observation.snapshot_input_fingerprint is not None
        and observation.snapshot_input_fingerprint == observation.current_input_fingerprint
        and observation.reader_ready
        and observation.critical_issue_count == 0
        and observation.evidence_index_readable
        and _conclusion_is_honest(observation)
    )
    review_export_passed = (
        generation_passed
        and observation.review_completed
        and observation.export_completed
    )
    return SuccessVerdict(
        generation_passed=generation_passed,
        review_export_passed=review_export_passed,
    )


@dataclass
class SmokeSessionState:
    session_id: str
    task_id: str | None = None
    last_seq: int = 0
    task_event_seq: int = 0
    handled_interrupt_ids: list[str] = field(default_factory=list)
    recovery_count: int = 0
    transport_count: int = 0
    accepted_outputs: list[str] = field(default_factory=list)
    issue_fingerprints: list[str] = field(default_factory=list)
    last_substantive_at: str | None = None
    api_down_since: str | None = None
    task_seconds_used: int = 0
    task_budget_renewals: int = 0
    last_error_fingerprint: str | None = None
    truncated: bool = False
    ledger_ref: str | None = None
    result_version: int | None = None
    result_revision: int | None = None
    result_hash: str | None = None
    duration_seconds: int | None = None
    call_count: int | None = None
    repair_count: int | None = None
    issue_summary: str | None = None
    create: bool = False
    execute: bool = False
    confirm: bool = False
    export: bool = False
    recovery_categories: list[str] = field(default_factory=list)
    logical_budget: int = 0
    transport_budget: int = 0
    approved_repo_urls: list[str] = field(default_factory=list)


class SmokeSession:
    def __init__(
        self,
        root: Path,
        session_id: str,
        *,
        clock: Callable[[], datetime],
        task_id: str | None = None,
    ) -> None:
        self.root = root
        self.session_id = session_id
        self.clock = clock
        self.directory = root / session_id
        self.state = SmokeSessionState(session_id=session_id, task_id=task_id)
        self.no_progress_limit = NO_PROGRESS_LIMIT
        self.api_failure_limit = API_FAILURE_LIMIT
        self.task_budget = TASK_BUDGET

    @classmethod
    def open(
        cls,
        root: Path,
        session_id: str,
        *,
        clock: Callable[[], datetime],
        task_id: str | None = None,
        no_progress_limit: timedelta | None = None,
        api_failure_limit: timedelta | None = None,
        task_budget: timedelta | None = None,
    ) -> "SmokeSession":
        session = cls(root, session_id, clock=clock, task_id=task_id)
        if no_progress_limit is not None:
            session.no_progress_limit = no_progress_limit
        if api_failure_limit is not None:
            session.api_failure_limit = api_failure_limit
        if task_budget is not None:
            session.task_budget = task_budget
        session._load()
        return session

    def limits(self) -> str | None:
        now = self.clock()
        if self.state.api_down_since is not None:
            started = _parse(self.state.api_down_since)
            if now - started >= self.api_failure_limit:
                return "api_failure_limit"
        if self.state.last_substantive_at is not None:
            last = _parse(self.state.last_substantive_at)
            if now - last >= self.no_progress_limit:
                return "no_substantive_progress"
        allowed = (1 + self.state.task_budget_renewals) * int(self.task_budget.total_seconds())
        if self.state.task_seconds_used >= allowed:
            return "task_budget_requires_approval"
        return None

    def note_api_down(self) -> None:
        if self.state.api_down_since is None:
            self.state.api_down_since = _iso(self.clock())
        self._append("api_down", substantive=False)

    def note_startup_failure(self) -> None:
        """Startup health and follow polling share one failure window."""
        self.note_api_down()

    def note_follow_failure(self) -> None:
        self.note_api_down()

    def note_api_up(self) -> None:
        self.state.api_down_since = None
        self._append("api_up", substantive=False)

    def remember_grant(
        self,
        *,
        create: bool,
        execute: bool,
        confirm: bool,
        export: bool,
        recovery_categories: list[str] | tuple[str, ...],
        logical_budget: int,
        transport_budget: int,
    ) -> None:
        """Persist this invocation's grant. Execute stays outside perform_authorized_action."""
        self.state.create = bool(create)
        self.state.execute = bool(execute)
        self.state.confirm = bool(confirm)
        self.state.export = bool(export)
        self.state.recovery_categories = [str(item) for item in recovery_categories]
        self.state.logical_budget = int(logical_budget)
        self.state.transport_budget = int(transport_budget)
        self._append("grant", substantive=False)

    def remember_approved_repos(self, urls: list[str] | tuple[str, ...]) -> None:
        cleaned = [str(item) for item in urls]
        if cleaned == self.state.approved_repo_urls:
            return
        self.state.approved_repo_urls = cleaned
        self._append("approved_repos", substantive=False)

    def advance_event_cursor(self, seq: int) -> None:
        if seq > self.state.last_seq:
            self.state.last_seq = int(seq)
            self._write_projection()

    def advance_task_event_seq(self, seq: int) -> None:
        """Move the task-event cursor only. The smoke-log sequence stays put."""
        if seq > self.state.task_event_seq:
            self.state.task_event_seq = int(seq)
            self._write_projection()

    def observe_status(self, status: str, *, error_fingerprint: str | None = None) -> None:
        """Status flaps and a repeated error do not count as progress."""
        if error_fingerprint is not None:
            self.state.last_error_fingerprint = error_fingerprint
            if error_fingerprint not in self.state.issue_fingerprints:
                self.state.issue_fingerprints.append(error_fingerprint)
        self._append(
            "status",
            substantive=False,
            payload={"status": status, "error_fingerprint": error_fingerprint},
        )

    def note_output(self, output_id: str) -> None:
        if output_id in self.state.accepted_outputs:
            self._append("output", substantive=False, payload={"output_id": output_id})
            return
        self.state.accepted_outputs.append(output_id)
        self.state.last_substantive_at = _iso(self.clock())
        self._append("output", substantive=True, payload={"output_id": output_id})

    def record_recovery(self, interrupt_id: str) -> None:
        if interrupt_id not in self.state.handled_interrupt_ids:
            self.state.handled_interrupt_ids.append(interrupt_id)
            self.state.recovery_count += 1
        self._append(
            "recovery",
            substantive=False,
            payload={"interrupt_id": interrupt_id},
        )

    def record_transport(self) -> None:
        self.state.transport_count += 1
        self._append("transport", substantive=False)

    def charge_task_seconds(self, seconds: int) -> None:
        self.state.task_seconds_used += seconds
        self._append("task_time", substantive=False, payload={"seconds": seconds})

    def renew_task_budget(self, *, approved: bool) -> None:
        if not approved:
            raise PermissionError("task budget renewal requires approval")
        self.state.task_budget_renewals += 1
        self._append("budget_renewal", substantive=False)

    def record_result(
        self,
        *,
        version: int,
        revision: int,
        result_hash: str,
        duration_seconds: int,
        call_count: int,
        repair_count: int,
        issue_summary: str,
    ) -> None:
        """Store a safe run summary. Secrets and raw credentials are refused."""
        if _contains_secret(result_hash) or _contains_secret(issue_summary):
            raise ValueError("smoke summary cannot store a secret")
        self.state.result_version = version
        self.state.result_revision = revision
        self.state.result_hash = result_hash
        self.state.duration_seconds = duration_seconds
        self.state.call_count = call_count
        self.state.repair_count = repair_count
        self.state.issue_summary = issue_summary
        self._append("result", substantive=False)

    def reconcile(
        self,
        *,
        task_id: str,
        unknown_paid: bool = False,
        durable_recovery_count: int | None = None,
    ) -> None:
        """Stop automatic resume when the log and durable task state disagree.

        This does not rewrite the session or lower a recorded budget.
        """
        if task_id != self.state.task_id:
            raise SmokeSessionDamaged("session task does not match durable state")
        if unknown_paid:
            raise SmokeSessionDamaged("unknown paid result blocks automatic resume")
        if (
            durable_recovery_count is not None
            and durable_recovery_count != self.state.recovery_count
        ):
            raise SmokeSessionDamaged("session recovery budget does not match durable state")

    def _load(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        events_path = self.directory / "events.jsonl"
        session_path = self.directory / "session.json"
        if not session_path.exists() and not events_path.exists():
            self.state.last_substantive_at = _iso(self.clock())
            self.state.ledger_ref = ISSUES_LEDGER
            self._write_projection()
            return
        if session_path.exists():
            try:
                saved = json.loads(session_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise SmokeSessionDamaged("session projection is damaged") from exc
            if not isinstance(saved, dict) or saved.get("session_id") != self.session_id:
                raise SmokeSessionDamaged("session id does not match the directory")
            saved_task = saved.get("task_id")
            if self.state.task_id and saved_task and self.state.task_id != saved_task:
                raise SmokeSessionDamaged("session task does not match the log")
        else:
            saved = None
        events, truncated = _read_events(events_path)
        if saved is not None and not events:
            self.state = _state_from_saved(saved)
            return
        replayed = _replay(events, session_id=self.session_id)
        replayed.truncated = truncated
        if saved is not None:
            saved_task = saved.get("task_id")
            if saved_task and replayed.task_id and saved_task != replayed.task_id:
                raise SmokeSessionDamaged("session task does not match the log")
            if replayed.task_id is None and saved_task:
                replayed.task_id = str(saved_task)
            if int(saved.get("recovery_count") or 0) > replayed.recovery_count:
                raise SmokeSessionDamaged("session budget is ahead of a damaged log")
            if saved.get("ledger_ref") and not replayed.ledger_ref:
                replayed.ledger_ref = str(saved["ledger_ref"])
            _keep_result_fields(replayed, saved)
            _keep_grant_fields(replayed, saved)
            saved_seq = int(saved.get("last_seq") or 0)
            if saved_seq > replayed.last_seq:
                replayed.last_seq = saved_seq
            saved_task_event_seq = int(saved.get("task_event_seq") or 0)
            if saved_task_event_seq > replayed.task_event_seq:
                replayed.task_event_seq = saved_task_event_seq
        self.state = replayed
        if self.state.last_substantive_at is None:
            self.state.last_substantive_at = _iso(self.clock())
        if self.state.ledger_ref is None:
            self.state.ledger_ref = ISSUES_LEDGER
        if truncated:
            self._write_projection()

    def _append(self, action: str, *, substantive: bool, payload: dict | None = None) -> None:
        self.state.last_seq += 1
        event = {
            "event_id": uuid4().hex,
            "seq": self.state.last_seq,
            "session_id": self.session_id,
            "task_id": self.state.task_id,
            "action": action,
            "substantive": substantive,
            "at": _iso(self.clock()),
            "recovery_count": self.state.recovery_count,
            "transport_count": self.state.transport_count,
            "task_seconds_used": self.state.task_seconds_used,
            "task_budget_renewals": self.state.task_budget_renewals,
            "handled_interrupt_ids": list(self.state.handled_interrupt_ids),
            "accepted_outputs": list(self.state.accepted_outputs),
            "last_substantive_at": self.state.last_substantive_at,
            "api_down_since": self.state.api_down_since,
            "last_error_fingerprint": self.state.last_error_fingerprint,
            "issue_fingerprints": list(self.state.issue_fingerprints),
            "ledger_ref": self.state.ledger_ref,
            "schema_version": SCHEMA_VERSION,
            "task_event_seq": self.state.task_event_seq,
            "result_version": self.state.result_version,
            "result_revision": self.state.result_revision,
            "result_hash": self.state.result_hash,
            "duration_seconds": self.state.duration_seconds,
            "call_count": self.state.call_count,
            "repair_count": self.state.repair_count,
            "issue_summary": self.state.issue_summary,
            "create": self.state.create,
            "execute": self.state.execute,
            "confirm": self.state.confirm,
            "export": self.state.export,
            "recovery_categories": list(self.state.recovery_categories),
            "logical_budget": self.state.logical_budget,
            "transport_budget": self.state.transport_budget,
            "approved_repo_urls": list(self.state.approved_repo_urls),
        }
        if payload:
            event.update(payload)
        path = self.directory / "events.jsonl"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._write_projection()

    def _write_projection(self) -> None:
        body = {
            "schema_version": SCHEMA_VERSION,
            "session_id": self.session_id,
            "task_id": self.state.task_id,
            "last_seq": self.state.last_seq,
            "task_event_seq": self.state.task_event_seq,
            "handled_interrupt_ids": list(self.state.handled_interrupt_ids),
            "recovery_count": self.state.recovery_count,
            "transport_count": self.state.transport_count,
            "accepted_outputs": list(self.state.accepted_outputs),
            "issue_fingerprints": list(self.state.issue_fingerprints),
            "last_substantive_at": self.state.last_substantive_at,
            "api_down_since": self.state.api_down_since,
            "task_seconds_used": self.state.task_seconds_used,
            "task_budget_renewals": self.state.task_budget_renewals,
            "truncated": self.state.truncated,
            "ledger_ref": self.state.ledger_ref,
            "result_version": self.state.result_version,
            "result_revision": self.state.result_revision,
            "result_hash": self.state.result_hash,
            "duration_seconds": self.state.duration_seconds,
            "call_count": self.state.call_count,
            "repair_count": self.state.repair_count,
            "issue_summary": self.state.issue_summary,
            "create": self.state.create,
            "execute": self.state.execute,
            "confirm": self.state.confirm,
            "export": self.state.export,
            "recovery_categories": list(self.state.recovery_categories),
            "logical_budget": self.state.logical_budget,
            "transport_budget": self.state.transport_budget,
            "approved_repo_urls": list(self.state.approved_repo_urls),
        }
        target = self.directory / "session.json"
        temporary = self.directory / "session.json.tmp"
        temporary.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)


def _read_events(path: Path) -> tuple[list[dict], bool]:
    if not path.exists():
        return [], False
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    parsed: list[dict] = []
    truncated = False
    for index, line in enumerate(raw_lines):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            if index == len(raw_lines) - 1:
                truncated = True
                break
            raise SmokeSessionDamaged("event log is damaged before the tail")
        if not isinstance(item, dict):
            raise SmokeSessionDamaged("event log is damaged before the tail")
        parsed.append(item)
    return parsed, truncated


def _state_from_saved(saved: dict) -> SmokeSessionState:
    return SmokeSessionState(
        session_id=str(saved["session_id"]),
        task_id=saved.get("task_id"),
        last_seq=int(saved.get("last_seq") or 0),
        task_event_seq=int(saved.get("task_event_seq") or 0),
        handled_interrupt_ids=[str(item) for item in saved.get("handled_interrupt_ids") or []],
        recovery_count=int(saved.get("recovery_count") or 0),
        transport_count=int(saved.get("transport_count") or 0),
        accepted_outputs=[str(item) for item in saved.get("accepted_outputs") or []],
        issue_fingerprints=[str(item) for item in saved.get("issue_fingerprints") or []],
        last_substantive_at=saved.get("last_substantive_at"),
        api_down_since=saved.get("api_down_since"),
        task_seconds_used=int(saved.get("task_seconds_used") or 0),
        task_budget_renewals=int(saved.get("task_budget_renewals") or 0),
        truncated=bool(saved.get("truncated")),
        ledger_ref=saved.get("ledger_ref"),
        result_version=_optional_int(saved.get("result_version")),
        result_revision=_optional_int(saved.get("result_revision")),
        result_hash=saved.get("result_hash"),
        duration_seconds=_optional_int(saved.get("duration_seconds")),
        call_count=_optional_int(saved.get("call_count")),
        repair_count=_optional_int(saved.get("repair_count")),
        issue_summary=saved.get("issue_summary"),
        create=bool(saved.get("create", False)),
        execute=bool(saved.get("execute", False)),
        confirm=bool(saved.get("confirm", False)),
        export=bool(saved.get("export", False)),
        recovery_categories=[str(item) for item in saved.get("recovery_categories") or []],
        logical_budget=int(saved.get("logical_budget") or 0),
        transport_budget=int(saved.get("transport_budget") or 0),
        approved_repo_urls=[str(item) for item in saved.get("approved_repo_urls") or []],
    )


def _replay(events: list[dict], *, session_id: str) -> SmokeSessionState:
    state = SmokeSessionState(session_id=session_id)
    seen: set[str] = set()
    last_seq = 0
    for event in events:
        event_id = str(event.get("event_id") or "")
        if event_id and event_id in seen:
            continue
        if event_id:
            seen.add(event_id)
        seq = int(event.get("seq") or 0)
        if seq < last_seq:
            raise SmokeSessionDamaged("event sequence went backwards")
        last_seq = seq
        state.last_seq = seq
        if "task_event_seq" in event:
            state.task_event_seq = max(
                state.task_event_seq, int(event.get("task_event_seq") or 0)
            )
        if event.get("task_id"):
            state.task_id = str(event["task_id"])
        state.recovery_count = int(event.get("recovery_count") or state.recovery_count)
        state.transport_count = int(event.get("transport_count") or state.transport_count)
        state.task_seconds_used = int(event.get("task_seconds_used") or state.task_seconds_used)
        state.task_budget_renewals = int(
            event.get("task_budget_renewals") or state.task_budget_renewals
        )
        interrupts = event.get("handled_interrupt_ids")
        if isinstance(interrupts, list):
            state.handled_interrupt_ids = [str(item) for item in interrupts]
        outputs = event.get("accepted_outputs")
        if isinstance(outputs, list):
            state.accepted_outputs = [str(item) for item in outputs]
        if event.get("last_substantive_at"):
            state.last_substantive_at = str(event["last_substantive_at"])
        state.api_down_since = event.get("api_down_since")
        if event.get("last_error_fingerprint"):
            state.last_error_fingerprint = str(event["last_error_fingerprint"])
        fingerprints = event.get("issue_fingerprints")
        if isinstance(fingerprints, list):
            state.issue_fingerprints = [str(item) for item in fingerprints]
        if event.get("ledger_ref"):
            state.ledger_ref = str(event["ledger_ref"])
        _keep_result_fields(state, event)
        _keep_grant_fields(state, event)
    return state


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    return int(value)


def _keep_result_fields(state: SmokeSessionState, saved: dict) -> None:
    if saved.get("result_hash"):
        state.result_version = _optional_int(saved.get("result_version"))
        state.result_revision = _optional_int(saved.get("result_revision"))
        state.result_hash = str(saved["result_hash"])
        state.duration_seconds = _optional_int(saved.get("duration_seconds"))
        state.call_count = _optional_int(saved.get("call_count"))
        state.repair_count = _optional_int(saved.get("repair_count"))
        summary = saved.get("issue_summary")
        state.issue_summary = str(summary) if summary is not None else None


def _keep_grant_fields(state: SmokeSessionState, saved: dict) -> None:
    """Old events omit the grant. Missing keys keep the previous value."""
    if "create" in saved:
        state.create = bool(saved.get("create"))
    if "execute" in saved:
        state.execute = bool(saved.get("execute"))
    if "confirm" in saved:
        state.confirm = bool(saved.get("confirm"))
    if "export" in saved:
        state.export = bool(saved.get("export"))
    categories = saved.get("recovery_categories")
    if isinstance(categories, list):
        state.recovery_categories = [str(item) for item in categories]
    if "logical_budget" in saved:
        state.logical_budget = int(saved.get("logical_budget") or 0)
    if "transport_budget" in saved:
        state.transport_budget = int(saved.get("transport_budget") or 0)
    urls = saved.get("approved_repo_urls")
    if isinstance(urls, list):
        state.approved_repo_urls = [str(item) for item in urls]


def _contains_secret(value: str) -> bool:
    lowered = value.lower()
    return any(token in lowered for token in _SECRET_TEXT)


def perform_authorized_action(grant: "SmokeGrant", action: str, call: Callable[[], object]) -> object:
    """Confirm and export stay inside an existing grant. Execute is not a grant."""
    if action not in {"confirm", "export"} or not grant.allows(action):
        raise PermissionError(f"{action} requires an existing smoke authorization")
    return call()


@dataclass(frozen=True)
class SmokeGrant:
    confirm: bool = False
    export: bool = False

    def allows(self, action: str) -> bool:
        if action == "confirm":
            return self.confirm
        if action == "export":
            return self.export
        return False


def observation_from_mapping(payload: dict) -> ReportObservation:
    def pairs(value: object) -> tuple[tuple[str, str], ...]:
        if not isinstance(value, list):
            return ()
        return tuple((str(item[0]), str(item[1])) for item in value)

    def texts(value: object) -> tuple[str, ...]:
        if not isinstance(value, list):
            return ()
        return tuple(str(item) for item in value)

    return ReportObservation(
        approved_repo_urls=texts(payload.get("approved_repo_urls")),
        card_identities=pairs(payload.get("card_identities")),
        published_identities=pairs(payload.get("published_identities")),
        comparison_repo_urls=texts(payload.get("comparison_repo_urls")),
        snapshot_input_fingerprint=payload.get("snapshot_input_fingerprint"),
        current_input_fingerprint=str(payload.get("current_input_fingerprint") or ""),
        reader_ready=bool(payload.get("reader_ready")),
        critical_issue_count=int(payload.get("critical_issue_count") or 0),
        evidence_index_readable=bool(payload.get("evidence_index_readable")),
        task_status=str(payload.get("task_status") or ""),
        review_completed=bool(payload.get("review_completed")),
        export_completed=bool(payload.get("export_completed")),
        conclusion_status=payload.get("conclusion_status"),
        limited_report=bool(payload.get("limited_report")),
    )


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()
