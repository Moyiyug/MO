"""Manual review of commands in a single live, evaluation-owned Repro session."""

from __future__ import annotations

import asyncio
import hmac
import json
import re

from starlette.responses import JSONResponse

if __package__:
    from .run_experiment_eval import CONTROL, _hash, _json
else:
    from run_experiment_eval import CONTROL, _hash, _json


_RUN = re.compile(r"^/repro/runs/([0-9a-f]{12})(?:/|$)")
_NEW_RUN = re.compile(r"^/repro/runs(?:/[0-9a-f]{12}/(?:recover|plan/revise-environment))?$")
_EXECUTE = re.compile(r"^/repro/runs/([0-9a-f]{12})/(?:execute|answers|continue)$")
_APPROVAL = re.compile(rf"^{CONTROL}/repro/([0-9a-f]{{12}})/approvals(?:/([0-9a-f]{{32}}))?$")
_REPRO_ATTEMPT = re.compile(r"repro:[0-9a-f]{32}")
_OUTCOMES = {"yes": "allowed-once", "deny": "rejected"}


class ApprovalOperator:
    def __init__(self, app, budget, output: str):
        self.app = app
        self.budget = budget
        self.output = output
        self.lock = asyncio.Lock()
        self.decided: set[str] = set()

    def can_mutate_repro(self, path: str, attempt: str) -> bool:
        if not _REPRO_ATTEMPT.fullmatch(attempt):
            return False
        parent = _RUN.match(path)
        return parent is None or self.budget.owns_repro_run(self.output, attempt, parent[1])

    def bind_run_response(self, path: str, method: str, batch: str, attempt: str, send):
        creation = _NEW_RUN.fullmatch(path)
        execution = _EXECUTE.fullmatch(path)
        if method != "POST" or not (creation or execution):
            return send
        status = 0
        body = bytearray()

        async def capture(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body" and 200 <= status < 300:
                body.extend(message.get("body", b""))
                if not message.get("more_body"):
                    view = json.loads(body)
                    run_id = view.get("id")
                    if isinstance(run_id, str) and re.fullmatch(r"[0-9a-f]{12}", run_id):
                        if creation:
                            self.budget.register_repro_run(self.output, attempt, run_id)
                        if (creation or execution[1] == run_id) and view.get("status") in {"running", "preparing"}:
                            self.budget.bind_repro_execution(self.output, run_id, batch)
            await send(message)

        return capture

    async def handle(self, request, receive, send, batch: str, attempt: str) -> bool:
        match = _APPROVAL.fullmatch(request.scope["path"])
        if not match:
            return False
        run_id, approval_id = match.groups()

        async def respond(body: dict, status=200):
            await JSONResponse(body, status_code=status)(request.scope, receive, send)
            return True

        if (not _REPRO_ATTEMPT.fullmatch(attempt) or self.budget.remaining(batch) <= 0
                or not self.budget.owns_repro_run(self.output, attempt, run_id)
                or not self.budget.repro_execution_in_batch(self.output, run_id, batch)):
            return await respond({"error": "approval_scope_invalid"}, 403)
        if (request.method, bool(approval_id)) not in {("GET", False), ("POST", True)}:
            return await respond({"error": "approval_method_invalid"}, 405)

        from mo_api.kernel.permissions.broker import get_broker
        from mo_api.repro.persistence import scrub
        from mo_api.repro.service import ReproError, get_repro_service

        async with self.lock:
            try:
                run = await asyncio.to_thread(get_repro_service().get, run_id)
            except ReproError:
                return await respond({"error": "approval_run_inactive"}, 404)
            session = getattr(run, "session", None)
            if session is None or run.status not in {"running", "preparing"}:
                return await respond({"error": "approval_run_inactive"}, 404)
            pending = {item["id"]: item for item in get_broker().list(session.id) if item["id"] not in self.decided}
            if request.method == "GET":
                return await respond({
                    "run_id": run_id,
                    "items": [{**scrub(item), "fingerprint": _hash(item)} for item in pending.values()],
                })
            try:
                decision = await request.json()
                outcome = _OUTCOMES[decision["decision"]]
                fingerprint = decision["fingerprint"]
                if (set(decision) != {"decision", "fingerprint"} or not isinstance(fingerprint, str)
                        or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)):
                    raise ValueError("unexpected decision fields")
            except (KeyError, TypeError, ValueError):
                return await respond({"error": "approval_decision_invalid"}, 400)
            current = pending.get(approval_id)
            if not current or not hmac.compare_digest(_hash(current), fingerprint):
                return await respond({"error": "approval_review_mismatch"}, 409)
            if outcome == "allowed-once" and current["detail"].get("to") == "danger-full-access":
                return await respond({"error": "approval_requires_isolation"}, 409)
            if self.budget.remaining(batch) <= 0:
                return await respond({"error": "approval_scope_invalid"}, 403)
            await self._decide(request.scope, receive, send, approval_id, outcome)
        return True

    async def _decide(self, scope, receive, send, approval_id: str, outcome: str):
        """Dispatch the checked body to the actual production decision endpoint."""
        path = f"/kernel/approvals/{approval_id}"
        body = _json({"outcome": outcome}).encode("utf-8")
        headers = [(k, v) for k, v in scope["headers"] if k.lower() not in {b"content-length", b"content-type"}]
        headers.extend(((b"content-type", b"application/json"), (b"content-length", str(len(body)).encode("ascii"))))
        forwarded = {**scope, "path": path, "raw_path": path.encode("ascii"), "query_string": b"", "headers": headers}
        sent = False

        async def rewritten_receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        async def remember_decision(message):
            if message["type"] == "http.response.start" and 200 <= message["status"] < 300:
                self.decided.add(approval_id)
            await send(message)

        await self.app(forwarded, rewritten_receive, remember_decision)
