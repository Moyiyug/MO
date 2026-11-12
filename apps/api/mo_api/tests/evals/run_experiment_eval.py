"""Drive the experiment reliability matrix through an isolated MO HTTP service."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

if __package__:
    from .experiment_eval_budget import MAX_ATTEMPT_CAP, SMOKE, TOTAL, Limits
    from .experiment_eval_files import checked_directory, open_record, record_exists, replace_record
else:
    from experiment_eval_budget import MAX_ATTEMPT_CAP, SMOKE, TOTAL, Limits
    from experiment_eval_files import checked_directory, open_record, record_exists, replace_record


API_ROOT = Path(__file__).resolve().parents[3]
ROOT = API_ROOT.parents[1]
HARNESS_ROOT = Path(__file__).resolve().parent
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "experiment_reliability" / "cases.json"
HISTORY = ROOT / "docs" / "research" / "assets" / "2026-11-11-product-audit" / "language-samples.json"
CONTROL = "/_experiment_eval"
REPRO_JOURNEYS = {
    "normal": ["import reviewed local snapshot", "approve fixed target", "explicit execute", "verify logs and artifacts"],
    "uv-alias": ["probe host interpreter", "review workspace environment", "approve new plan", "explicit execute"],
    "install-recovery": ["inject network failure", "cancel", "review cache or retry evidence", "approve recovery plan"],
    "restart": ["stop/restart isolated service at recorded boundaries", "read durable evidence", "review recovery plan"],
}
_STATUSES = {"passed", "failed", "incomplete", "awaiting_review"}
_DIVISION_SLASH = re.compile(
    r"(?<=[0-9)\]}|）】])([ \t]*)/(?="
    r"(?:\d+(?:\.\d+)?|[A-Za-zα-ωΑ-Ω][\u0300-\u036f]*)(?![\w./\\])|[（(]\d)"
)
_OPERATOR_ACTIONS = (
    "manual_material_transfer", "outside_environment_repair", "required_approval",
    "repeated_approval", "repeated_invalid_command", "repeated_experiment_suggestion",
)


def _read(path: Path):
    with open_record(path, "r") as handle:
        return json.load(handle)


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _hash(value) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _hash_files(paths: list[Path], base: Path) -> str:
    return _hash({path.relative_to(base).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths})


def code_identity(api_root: Path) -> dict:
    product = api_root / "mo_api"
    sources = [path for path in product.rglob("*") if path.is_file()
               and path.suffix in {".py", ".json", ".md", ".yaml"}
               and "tests" not in path.relative_to(product).parts]
    prompts = [
        path for path in sources
        if {"prompts", "profiles", "skills"} & set(path.relative_to(product).parts)
        or path.name in {"runtime.py", "model_protocol.py", "notebook_service.py", "notebook_studio.py",
                         "proposal_service.py", "experiment_expression.py"}
    ]
    return {"code_sha256": _hash_files([*sources, api_root / "model_profiles.json"], api_root),
            "prompt_sha256": _hash_files(prompts, api_root)}


def _fixture() -> dict:
    fixture = _read(FIXTURE)
    cases = fixture["cases"]
    historical = {row["case"] for row in _read(HISTORY)["cases"]}
    groups = defaultdict(list)
    for case in cases:
        groups[case["category"]].append(case)
        if not set(case.get("historical_cases", ())) <= historical:
            raise ValueError("fixture references an unknown historical case")
        if case.get("proposal_stage", "converge") not in {"intake", "converge"}:
            raise ValueError("invalid Proposal fixture stage")
    if (len(groups) != 6 or len({case["id"] for case in cases}) != 18
            or any(len(items) != 3 or sum(bool(c.get("held_out")) for c in items) != 1 for items in groups.values())):
        raise ValueError("the experiment fixture requires six categories with three cases each, one held out")
    return fixture


def _identity(stage: str, fixture: dict, code: dict) -> dict:
    harness = [HARNESS_ROOT / name for name in ("run_experiment_eval.py", "serve_experiment_eval.py", "prepare_experiment_repro.py")]
    harness.extend(HARNESS_ROOT.glob("experiment_eval_*.py"))
    return {
        "schema_version": 1,
        "stage": stage,
        **code,
        "harness_sha256": _hash_files(harness, HARNESS_ROOT),
        "fixture_sha256": _hash([{k: v for k, v in case.items() if k not in {"checks", "blockers"}}
                                for case in fixture["cases"]]),
        "rubric_sha256": _hash([
            fixture["rubric_version"], fixture["rubric_axes"],
            [(case["id"], case["checks"], case["blockers"]) for case in fixture["cases"]],
        ]),
        "historical_sha256": hashlib.sha256(HISTORY.read_bytes()).hexdigest(),
    }


def _read_jsonl(path: Path) -> list[dict]:
    if not record_exists(path):
        return []
    result = []
    with open_record(path, "r") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("not an object")
            except ValueError as exc:
                raise ValueError(f"{path.name} line {number} is damaged") from exc
            result.append(row)
    return result


def load_attempts(directory: Path) -> list[dict]:
    return _read_jsonl(directory / "attempts.jsonl")


def _check_identity(directory: Path, identity: dict) -> None:
    directory = checked_directory(directory)
    manifest = directory / "run-identity.json"
    if record_exists(manifest):
        if _read(manifest) != identity:
            raise ValueError("run identity changed; preserve this directory and select a new --out")
    elif record_exists(directory / "attempts.jsonl"):
        raise ValueError("attempts exist without their run identity")
    else:
        directory.mkdir(parents=True, exist_ok=True)
        with open_record(manifest, "x") as handle:
            handle.write(_json(identity) + "\n")


def append_attempt(directory: Path, attempt: dict, identity: dict) -> None:
    _check_identity(directory, identity)
    if attempt.get("status") not in _STATUSES or not attempt.get("attempt_id"):
        raise ValueError("invalid attempt status or missing attempt identifier")
    if any(row["attempt_id"] == attempt["attempt_id"] for row in load_attempts(directory)):
        raise ValueError("duplicate attempt identifier")
    with open_record(directory / "attempts.jsonl", "a") as handle:
        handle.write(_json({"usage": None, **attempt}) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def summarize(attempts: list[dict], reviews: list[dict] | None = None) -> dict:
    judgments = {}
    for review in reviews or []:
        if not review.get("reviewer") or review.get("status") not in {"passed", "failed"}:
            raise ValueError("review needs a reviewer and passed/failed judgment")
        if review["status"] == "passed" and (review.get("blockers") or any(
            review.get("axes", {}).get(axis) != "passed" for axis in ("事实", "范围", "行动", "可读性")
        )):
            raise ValueError("passed review requires all four axes and no blocker")
        if review["attempt_id"] in judgments:
            raise ValueError("more than one judgment for an attempt")
        judgments[review["attempt_id"]] = review["status"]
    if set(judgments) - {row["attempt_id"] for row in attempts if row["status"] == "awaiting_review"}:
        raise ValueError("review must refer to an attempt awaiting human review")

    per_case_round = defaultdict(list)
    held_out_first = {}
    by_status = defaultdict(int)
    repro_acceptance = {"verified_target": set(), "safe_stop": set()}
    retests = []
    for row in attempts:
        status = judgments.get(row["attempt_id"], row["status"])
        if row.get("retest_of"):
            retests.append({**{key: row[key] for key in ("attempt_id", "sample_id", "round", "retest_of")},
                            "held_out": bool(row.get("held_out")), "status": status})
            continue
        per_case_round[(row["sample_id"], row["round"])].append(status)
        by_status[status] += 1
        if row.get("held_out"):
            held_out_first.setdefault(row["sample_id"], status)
        if row.get("channel") == "repro" and status == "passed" and row.get("acceptance") in repro_acceptance:
            repro_acceptance[row["acceptance"]].add(row["sample_id"])
    return {
        "attempts": len(attempts),
        "case_rounds": len(per_case_round),
        "first_attempt_passed": sum(rows[0] == "passed" for rows in per_case_round.values()),
        "eventual_passed": sum("passed" in rows for rows in per_case_round.values()),
        "attempt_statuses": dict(by_status),
        "held_out_first": held_out_first,
        "attempts_missing_usage": sum(row.get("usage") is None for row in attempts),
        "repro_acceptance": {kind: len(ids) for kind, ids in repro_acceptance.items()},
        **({"retests": retests} if retests else {}),
    }


def _operator_action_counts(attempts: list[dict], actions: list[dict]) -> dict[str, int | None]:
    attempt_ids = {row["attempt_id"] for row in attempts}
    counts = dict.fromkeys(_OPERATOR_ACTIONS)
    seen = set()
    for action in actions:
        attempt, kind, count, evidence = (action.get(key) for key in ("attempt_id", "kind", "count", "evidence"))
        if not isinstance(attempt, str) or attempt not in attempt_ids:
            raise ValueError("operator action must refer to a recorded attempt")
        if (kind not in _OPERATOR_ACTIONS or type(count) is not int or count < 0
                or not isinstance(evidence, str) or not evidence.strip()):
            raise ValueError("operator action requires a known kind, nonnegative count and evidence")
        key = (attempt, kind, evidence.strip())
        if key in seen:
            raise ValueError("duplicate operator action evidence for an attempt")
        seen.add(key)
        counts[kind] = (counts[kind] or 0) + count
    return counts


def _repro_completion(journeys) -> dict:
    def events(row):
        return {event["action"] for event in row.get("journey_events", ())}

    executed = first = recovery_started = recovered = 0
    for rows in journeys:
        if any("safe_stop" in (row.get("expected_acceptance"), row.get("acceptance")) for row in rows):
            continue
        verified = next((row for row in rows if row["status"] == "passed" and row.get("acceptance") == "verified_target"), None)
        executed += any("execute" in events(row) for row in rows)
        recovery_started += any("recover" in events(row) for row in rows)
        if verified is not None:
            if "recover" in events(verified):
                recovered += 1
            elif "execute" in events(verified):
                first += 1
    return {"target_journeys_executed": executed, "first_verified_targets": first,
            "first_completion_rate": first / executed if executed else None, "recovery_journeys_started": recovery_started,
            "verified_after_recovery": recovered, "recovery_completion_rate": recovered / recovery_started if recovery_started else None}


def _case_measurement(channel: str | None, sample: str, number: int, rows: list[dict]) -> dict:
    # Repro snapshots are cumulative across the pauses of one transport attempt.
    snapshots = {row.get("transport_attempt_id", row["attempt_id"]): row.get("transports") for row in rows}
    sends = None if None in snapshots.values() else [send for snapshot in snapshots.values() for send in snapshot]
    costs = [send.get("cost") for send in sends] if sends is not None else None
    known_cost = sum(cost for cost in costs if cost is not None) if costs is not None else None
    seconds = [row.get("seconds") for row in rows]
    return {"channel": channel, "sample_id": sample, "round": number,
            "seconds": round(sum(seconds), 3) if None not in seconds else None,
            "transport_attempts": len(sends) if sends is not None else None,
            "known_estimated_cost_usd": known_cost,
            "estimated_cost_usd": known_cost if costs is not None and None not in costs else None}


def isolated_base(value: str) -> str:
    url = urllib.parse.urlsplit(value)
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "::1", "localhost"} or url.username
            or url.password or url.path not in {"", "/"} or url.query or url.fragment or not url.port or url.port == 8000):
        raise ValueError("--base-url must identify an isolated loopback HTTP port other than 8000")
    return value.rstrip("/")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Api:
    def __init__(self, base: str, token: str):
        self.base = base
        self.token = token
        self.batch = ""
        self.attempt = ""
        self.deadline = float("inf")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def call(self, method: str, path: str, body=None, *, control=False, want="json"):
        timeout = 15.0 if control else min(30.0, self.deadline - time.monotonic())
        if timeout <= 0:
            raise TimeoutError("batch_deadline")
        request = urllib.request.Request(
            self.base + path, data=_json(body).encode("utf-8") if body is not None else None, method=method,
            headers={"Content-Type": "application/json", "X-Experiment-Token": self.token,
                     "X-Experiment-Batch": self.batch, "X-Experiment-Attempt": self.attempt},
        )
        try:
            with self.opener.open(request, timeout=timeout) as response:
                data = response.read()
                if want == "evidence":
                    return data, response.headers.get("X-Repro-Evidence-SHA256"), response.headers.get("X-Repro-View-SHA256")
        except urllib.error.HTTPError as exc:
            try:
                error = json.loads(exc.read(4096)).get("error")
            except (AttributeError, ValueError):
                error = None
            safe = error if isinstance(error, str) and re.fullmatch(r"[a-zA-Z0-9_]{1,50}", error) else f"HTTP_{exc.code}"
            raise RuntimeError(safe) from None
        if want == "bytes":
            return data
        return json.loads(data) if data else None


def _poll(api: Api, callback):
    while time.monotonic() < api.deadline:
        result = callback()
        if result is not None:
            return result
        time.sleep(min(1.0, max(0, api.deadline - time.monotonic())))
    raise TimeoutError("batch_deadline")


def _prepare_content_sample(api: Api, sample: dict) -> tuple[str, dict]:
    title = f"实验可靠性 {sample['id']}"
    if sample["channel"] == "proposal":
        proposal = api.call("POST", "/api/proposals", {"title": title, "seed": sample["prompt"], "depth": "fast"})
        notebook_id = proposal["conversation_id"]
    else:
        notebook_id = api.call("POST", "/api/conversations", {"title": title})["id"]
    source = api.call("POST", f"/api/notebooks/{notebook_id}/sources",
                      {"kind": "text", "title": "实验材料", "text": sample["source"]})
    if sample["id"] in {"progress-held-out", "progress-known", "metrics-known"}:
        settings_path = f"/api/notebooks/{notebook_id}/settings"
        settings = api.call("GET", settings_path)
        api.call("PATCH", settings_path, {"response_length": "shorter", "expected_revision": settings["revision"]})
    if sample["channel"] == "proposal" and sample.get("proposal_stage", "converge") == "converge":
        # Design samples reach the draft tools with their supplied sources and no network scan.
        for stage in ("landscape", "converge"):
            view = api.call("POST", f"/api/proposals/{notebook_id}/advance", {"force": True})
            if view["stage"] != stage:
                raise RuntimeError("proposal_setup_stage_mismatch")
    return notebook_id, source


def _content_sample(api: Api, sample: dict) -> dict:
    notebook_id, source = _prepare_content_sample(api, sample)
    channel = sample["channel"]

    if channel == "studio":
        note = api.call("POST", f"/api/notebooks/{notebook_id}/studio",
                        {"kind": "principles", "focus": sample["prompt"], "intent": "experiment"})

        def ready():
            notes = api.call("GET", f"/api/notebooks/{notebook_id}/notes")
            result = next((item for item in notes if item["id"] == note["id"]), {})
            if result.get("status") == "failed":
                raise RuntimeError("studio_failed")
            return result if result.get("status") == "ready" else None
    else:
        accept = api.call("POST", f"/api/conversations/{notebook_id}/messages",
                          {"content": sample["prompt"], "idempotency_key": api.attempt})
        turn_id = accept["turn_id"]

        def ready():
            conversation = api.call("GET", f"/api/conversations/{notebook_id}")
            if conversation.get("failure") or conversation.get("status") == "failed":
                raise RuntimeError("conversation_failed")
            if conversation.get("status") == "waiting_user":
                raise RuntimeError("user_decision_required")
            if conversation.get("active_turn_id"):
                return None
            messages = api.call("GET", f"/api/conversations/{notebook_id}/messages?limit=20")
            reply = next((message for message in reversed(messages["items"])
                          if message.get("role") == "assistant" and message.get("turn_id") == turn_id), None)
            if channel == "proposal":
                state = api.call("GET", f"/api/proposals/{notebook_id}")
                frontier = state.get("frontier") or {}
                questions = frontier.get("questions", []) if frontier.get("open") else []
                if reply is not None or questions:
                    return {**(reply or {}), "proposal_state": state, "questions": questions}
            return reply
    reply = _poll(api, ready)
    content = reply.get("content") or ""
    questions = reply.get("questions", []) if channel == "proposal" else []
    if not content and not questions:
        raise RuntimeError("empty_content")
    # Select only public reply fields and remove secret/path-shaped values before retaining the text.
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))

    result = {"content": _answer_text(content), "source_ref": source.get("ref"), "notebook_id": notebook_id}
    if channel == "proposal":
        state = reply["proposal_state"]
        result["proposal"] = {**{key: state.get(key) for key in ("stage", "experiment_design", "experiment_review", "gate")},
                              "open_questions": [
                                  {**{key: _answer_text(card[key]) for key in ("id", "kind", "question", "recommended_answer", "why")
                                      if isinstance(card.get(key), str)},
                                   "options": [_answer_text(option) for option in card.get("options", [])]}
                                  for card in questions]}
    return result


def _answer_text(text: str) -> str:
    from mo_api.repro.public_view import public_text

    # Repro also treats slash-prefixed fragments as paths. Keep a division
    # operator in math contexts while the shared sanitizer handles the text.
    marker = "\ue000"
    while marker in text:
        marker += "\ue000"
    protected = _DIVISION_SLASH.sub(lambda match: match[1] + marker, text)
    return public_text(protected).replace(marker, "/")


def _case_plan(args, fixture: dict) -> list[tuple[dict, int]]:
    if args.suite == "repro":
        return []
    cases = fixture["cases"]
    if selectors := getattr(args, "retest", None):
        by_id = {case["id"]: case for case in cases}
        selected = []
        for selector in selectors:
            match = re.fullmatch(r"([a-z0-9-]+):([12])", selector)
            if match is None or match[1] not in by_id:
                raise ValueError("--retest requires a known sample ID and round, e.g. rl-known:1")
            selected.append((by_id[match[1]], int(match[2])))
        if len(set(selectors)) != len(selectors):
            raise ValueError("duplicate --retest selection")
        return selected
    if args.smoke:
        planned = [(case, 1) for case in cases if case["id"] in {"metrics-known", "stats-known", "progress-known"}]
        if len(planned) != 3:
            raise ValueError("smoke fixture must include its three known samples")
        return planned
    return [(case, number) for number in (1, 2) for case in cases]


def _retest_bindings(args, fixture: dict, out: Path, plan: list[tuple[dict, int]]) -> dict:
    if not getattr(args, "retest", None):
        return {}
    if not out.is_relative_to(ROOT / "output"):
        raise ValueError("--out must be inside this project's ignored output directory")
    prior = checked_directory(args.retest_from)
    if prior.parent != out.parent:
        raise ValueError("prior and retest outputs must share the original shared budget directory")
    source = _read(prior / "run-identity.json")
    current = _identity(args.stage, fixture, {})
    comparison = ("stage", "fixture_sha256", "rubric_sha256", "historical_sha256")
    if not isinstance(source, dict) or any(source.get(key) != current[key] for key in comparison):
        raise ValueError("prior retest identity differs in stage, fixture, rubric or historical inputs")
    prior_attempts = {(row.get("sample_id"), row.get("round"), row.get("channel")): row
                      for row in load_attempts(prior) if not row.get("retest_of")}
    bindings = {}
    for case, number in plan:
        row = prior_attempts.get((case["id"], number, case["channel"]))
        if row is None or row.get("status") not in _STATUSES or not row.get("attempt_id"):
            raise ValueError(f"no prior attempt for retest {case['id']}:{number}")
        bindings[case["id"], number] = {"output": prior.name, "attempt_id": row["attempt_id"],
                                         "identity_sha256": _hash(source)}
    return bindings


def _select_repro_cases(cases: list[dict], selected: list[str]) -> list[dict]:
    if len(set(selected)) != len(selected):
        raise ValueError("duplicate --repro-case selection")
    if set(selected) - {case["id"] for case in cases}:
        raise ValueError("unknown Repro journey ID in --repro-case")
    return [case for case in cases if case["id"] in selected] if selected else cases


def _load_repro_cases(args, out: Path | None) -> list[dict]:
    if __package__:
        from .experiment_eval_journeys import load_journeys
    else:
        from experiment_eval_journeys import load_journeys
    return _select_repro_cases(load_journeys(args.repro_targets, out=out), getattr(args, "repro_case", ()))


def _dry_run(args, fixture) -> int:
    cases = _case_plan(args, fixture)
    retests = _retest_bindings(args, fixture, checked_directory(args.out), cases) if args.retest else {}
    repro_cases = _load_repro_cases(args, args.out) if args.repro_case else []
    print(_json({
        "mode": "dry-run", "stage": args.stage, "model_calls": 0,
        "identity": _identity(args.stage, fixture, code_identity(API_ROOT)),
        "content_samples": len({case["id"] for case, _ in cases}), "content_outputs": len(cases),
        "held_out_samples": len({case["id"] for case, _ in cases if case.get("held_out") and not retests}),
        "case_ids": list(dict.fromkeys(case["id"] for case, _ in cases)),
        **({"retests": [{"sample_id": key[0], "round": key[1], "retest_of": value}
                        for key, value in retests.items()]} if retests else {}),
        **({"repro_selection": [case["id"] for case in repro_cases]} if repro_cases else {}),
        "repro_journeys": REPRO_JOURNEYS if args.suite != "language" else {},
        "risk_actions": ["reviewed dependency installation and network retries require product approval",
                         "each execution or recovery plan has its own approval and explicit execute"],
        "budget": {"smoke": asdict(SMOKE), "total": asdict(TOTAL), "effective": asdict(args.limits)},
    }))
    return 0


def _live(args, fixture) -> int:
    base = isolated_base(args.base_url)
    out = checked_directory(args.out)
    plan = _case_plan(args, fixture)
    if not out.is_relative_to(ROOT / "output"):
        raise ValueError("--out must be inside this project's ignored output directory")
    retests = _retest_bindings(args, fixture, out, plan)
    require_model_response = args.smoke or bool(retests)
    for name in ("run-identity.json", "attempts.jsonl", "reviews.jsonl", "operator-actions.jsonl", "summary.json", "review-table.md",
                 "inflight.json", "active-batch.json", "isolated-server.json"):
        record_exists(out / name)
    journeys = []
    if args.suite != "language":
        journeys = _load_repro_cases(args, out)
        for case in journeys:
            record_exists(out / "journeys" / f"{case['id']}.json")
    marker = _read(out / "isolated-server.json")
    if marker.get("base_url") != base or marker.get("stage") != args.stage or marker.get("output") != str(out):
        raise ValueError("the isolated server marker does not match this output, stage and port")
    api = Api(base, marker["token"])
    identity = api.call("GET", f"{CONTROL}/status", control=True)
    if identity.get("instance") != marker["instance"] or identity.get("stage") != args.stage:
        raise ValueError("the server did not prove this isolated instance's identity")
    api.instance = identity["instance"]
    fault_source = identity.get("install_fault_source_hash")
    required_faults = {case["source_manifest_hash"] for case in journeys if case.get("fault_origin") == "injected"}
    if required_faults and (not fault_source or required_faults != {fault_source}):
        raise ValueError("injected Repro journey requires the matching isolated launcher fault source hash")
    code = dict(identity["code"])
    if fault_source:
        code["install_fault_source_hash"] = fault_source
    _check_identity(out, _identity(args.stage, fixture, code))
    manifest = _read(out / "run-identity.json")
    batch = api.call("POST", f"{CONTROL}/begin", {"limits": asdict(args.limits), "smoke": args.smoke}, control=True)
    api.batch = batch["batch"]
    started = time.monotonic()
    deadline = started + batch["remaining"]
    failed = 0
    successful = False
    try:
        existing = load_attempts(out)
        inflight = out / "inflight.json"
        if record_exists(inflight):
            unclosed = _read(inflight)
            if not any(row["attempt_id"] == unclosed["attempt_id"] for row in existing):
                transports = api.call("GET", f"{CONTROL}/attempts/{unclosed['attempt_id']}", control=True)
                append_attempt(out, {**unclosed, "status": "incomplete", "reason": "runner_interrupted",
                                     "usage": _total_usage(transports), "transports": transports}, manifest)
            inflight.unlink()
        received = {
            (row["sample_id"], row["round"])
            for row in existing
            if row["status"] in {"passed", "awaiting_review"}
            and row.get("retest_of") == retests.get((row["sample_id"], row["round"]))
            and (not require_model_response or _model_response_recorded(row.get("transports", [])))
        }
        for case, number in plan:
            key = case["id"], number
            if key in received:
                continue
            attempt = uuid.uuid4().hex
            api.attempt = attempt
            api.deadline = min(deadline, time.monotonic() + 240)
            result = {"attempt_id": attempt, "sample_id": case["id"], "round": number,
                      "held_out": bool(case.get("held_out")), "channel": case["channel"], "status": "awaiting_review"}
            if key in retests:
                result["retest_of"] = retests[key]
            with open_record(inflight, "x") as handle:
                handle.write(_json(result) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            attempt_started = time.monotonic()
            try:
                result.update(_content_sample(api, case))
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                failed += 1
                result["status"] = "incomplete" if isinstance(exc, TimeoutError) else "failed"
                reason = str(exc)
                result["reason"] = reason if re.fullmatch(r"[A-Za-z0-9_]{1,60}", reason) else type(exc).__name__
            transports = api.call("GET", f"{CONTROL}/attempts/{attempt}", control=True)
            if result["status"] == "awaiting_review":
                if require_model_response and not _model_response_recorded(transports):
                    failed += 1
                    result.update(status="incomplete", reason=("smoke_model_response_missing" if args.smoke
                                                               else "retest_model_response_missing"))
                else:
                    received.add(key)
            result["transports"] = transports
            result["usage"] = _total_usage(transports)
            result["seconds"] = round(time.monotonic() - attempt_started, 3)
            append_attempt(out, result, manifest)
            inflight.unlink()
            if time.monotonic() >= deadline:
                break
        if journeys:
            failed += _repro_samples(api, journeys, out, manifest, deadline)
        successful = not failed and all((case["id"], number) in received for case, number in plan) and time.monotonic() < deadline
    finally:
        active_error = sys.exc_info()[0] is not None
        try:
            api.call("POST", f"{CONTROL}/finish", {"successful": successful}, control=True)
        except (OSError, RuntimeError, ValueError):
            if not active_error:
                raise
    summary = _summary(out)
    summary["budget"] = api.call("GET", f"{CONTROL}/budget", control=True)
    summary["elapsed_seconds"] = round(time.monotonic() - started, 3)
    summary["profiles"] = identity["profiles"]
    if getattr(args, "repro_case", None):
        summary["repro_selection"] = [case["id"] for case in journeys]
    replace_record(out / "summary.json", _json(summary) + "\n")
    _write_review_table(out, fixture)
    print(_json(summary))
    return int(not successful)


def _model_response_recorded(transports: list[dict]) -> bool:
    return any(row.get("phase") == "response_recorded" for row in transports)


def _total_usage(transports: list[dict]) -> dict | None:
    if not transports or any(row.get("usage") is None for row in transports):
        return None
    usage = defaultdict(int)
    for row in transports:
        for field, value in row["usage"].items():
            usage[field] += value
    return dict(usage)


def _repro_samples(api: Api, journeys: list[dict], out: Path, identity: dict, deadline: float) -> int:
    if __package__:
        from .experiment_eval_journeys import run_journeys
    else:
        from experiment_eval_journeys import run_journeys
    handoff = out / "active-batch.json"
    replace_record(handoff, _json({"instance": api.instance, "batch": api.batch}) + "\n")
    print("Repro active. Review any pending commands in a second terminal with --pending-approvals --journey.", file=sys.stderr)
    try:
        return run_journeys(api, journeys, out, identity, deadline)
    finally:
        handoff.unlink(missing_ok=True)


def _operator(args) -> int:
    out = checked_directory(args.out)
    if not out.is_relative_to(ROOT / "output"):
        raise ValueError("--out must be inside this project's ignored output directory")
    if not re.fullmatch(r"[a-z0-9-]{1,50}", args.journey or ""):
        raise ValueError("--journey must be the active Repro manifest ID")
    base = isolated_base(args.base_url)
    marker = _read(out / "isolated-server.json")
    handoff = _read(out / "active-batch.json")
    if (marker.get("base_url") != base or marker.get("stage") != args.stage or marker.get("output") != str(out)
            or marker.get("instance") != handoff.get("instance")):
        raise ValueError("the Repro handoff belongs to a different isolated instance")
    state = _read(out / "journeys" / f"{args.journey}.json")
    run_id = state.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{12}", run_id):
        raise ValueError("this journey does not have a run yet")
    attempt = state.get("attempt_id")
    if not isinstance(attempt, str) or not re.fullmatch(r"repro:[0-9a-f]{32}", attempt):
        raise ValueError("this journey does not have an evaluation attempt")
    api = Api(base, marker["token"])
    api.batch = handoff["batch"]
    api.attempt = attempt
    path = f"{CONTROL}/repro/{run_id}/approvals"
    if args.pending_approvals:
        result = api.call("GET", path, control=True)
    else:
        if not re.fullmatch(r"[0-9a-f]{32}", args.decide_approval):
            raise ValueError("--decide-approval requires the exact pending approval ID")
        if not re.fullmatch(r"[0-9a-f]{64}", args.fingerprint or "") or args.decision is None:
            raise ValueError("a decision requires --fingerprint and an explicit --decision yes or deny")
        result = api.call("POST", f"{path}/{args.decide_approval}",
                          {"decision": args.decision, "fingerprint": args.fingerprint}, control=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _summary(out: Path) -> dict:
    attempts = load_attempts(out)
    cases = defaultdict(list)
    for row in attempts:
        retest = row.get("retest_of")
        cases[(row.get("channel"), row["sample_id"], row["round"], _hash(retest) if retest else None)].append(row)
    return {"identity": _read(out / "run-identity.json"),
            **summarize(attempts, _read_jsonl(out / "reviews.jsonl")),
            "operator_actions": _operator_action_counts(attempts, _read_jsonl(out / "operator-actions.jsonl")),
            "repro_completion": _repro_completion(rows for (channel, _, _, _), rows in cases.items() if channel == "repro"),
            "case_measurements": [
                {**_case_measurement(channel, sample, number, rows),
                 **({"retest_of": rows[0]["retest_of"]} if retest else {})}
                for (channel, sample, number, retest), rows in cases.items()
            ]}


def _write_review_table(out: Path, fixture: dict) -> None:
    cases = {case["id"]: case for case in fixture["cases"]}
    rows = ["# 人工复核", "", "按事实、范围、行动、可读性逐项判断。严重错误计为阻断。"]
    for attempt in load_attempts(out):
        if attempt["status"] != "awaiting_review" or attempt["sample_id"] not in cases:
            continue
        case = cases[attempt["sample_id"]]
        label = f" · 定向复测（原尝试 {attempt['retest_of']['attempt_id']}）" if attempt.get("retest_of") else ""
        rows.extend(("", f"## {case['id']} · 第 {attempt['round']} 轮 · {attempt['attempt_id']}{label}", "",
                     *(f"- [ ] {check}" for check in case["checks"]),
                     *(f"- 阻断项：{blocker}" for blocker in case["blockers"])))
    replace_record(out / "review-table.md", "\n".join(rows) + "\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--summarize", action="store_true")
    mode.add_argument("--pending-approvals", action="store_true")
    mode.add_argument("--decide-approval")
    parser.add_argument("--suite", choices=("language", "repro", "all"), default="all")
    parser.add_argument("--stage", choices=("before", "after"), default="after")
    parser.add_argument("--base-url", default="http://127.0.0.1:18120")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--max-attempts", type=int, default=TOTAL.max_attempts,
                        help="shared transport attempt limit, bounded by the isolated launcher's attempt cap")
    parser.add_argument("--max-cost-usd", type=float, default=TOTAL.max_cost_usd)
    parser.add_argument("--wall-time-s", type=int, default=TOTAL.wall_time_s)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--repro-targets", type=Path)
    parser.add_argument("--repro-case", action="append", default=[], metavar="ID",
                        help="run only these journey IDs, in manifest order (repeatable)")
    parser.add_argument("--retest", action="append", default=[], metavar="SAMPLE:ROUND",
                        help="retest a prior language sample and round (repeatable)")
    parser.add_argument("--retest-from", type=Path, help="earlier output directory under the same shared budget")
    parser.add_argument("--journey")
    parser.add_argument("--fingerprint")
    parser.add_argument("--decision", choices=("yes", "deny"))
    args = parser.parse_args(argv)
    try:
        args.limits = Limits(args.max_attempts, args.max_cost_usd, args.wall_time_s, attempt_cap=MAX_ATTEMPT_CAP)
        if (args.retest or args.retest_from is not None) and (
            not (args.live or args.dry_run) or args.suite != "language" or args.smoke
            or not args.retest or args.retest_from is None or args.out is None
        ):
            parser.error("--retest requires --suite language, --retest-from and --out without --smoke")
        if args.repro_case and (not (args.live or args.dry_run) or args.suite == "language" or args.repro_targets is None):
            parser.error("--repro-case requires --suite all/repro and --repro-targets")
        if args.summarize:
            if args.out is None:
                parser.error("--summarize requires --out")
            print(_json(_summary(args.out)))
            return 0
        if args.pending_approvals or args.decide_approval:
            if args.out is None:
                parser.error("approval commands require --out")
            return _operator(args)
        fixture = _fixture()
        if args.dry_run:
            return _dry_run(args, fixture)
        if args.out is None:
            parser.error("--live requires --out")
        if args.smoke and args.suite != "language":
            parser.error("--smoke requires --suite language")
        if args.suite != "language" and args.repro_targets is None:
            parser.error("--suite all/repro requires a reviewed --repro-targets manifest")
        os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
        return _live(args, fixture)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"experiment evaluation stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
