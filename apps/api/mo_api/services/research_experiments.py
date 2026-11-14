"""Connect versioned research proposals to the existing Repro approval and execution boundary."""

from __future__ import annotations

import asyncio
import shutil
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..repro import persistence
from ..repro.public_view import public_text
from ..repro.research_execution import (
    COMMAND_SECONDS, EVALUATION_REUSED, EVALUATION_REUSED_MESSAGE, PREFLIGHT_SECONDS, budget, evaluation_changed,
)
from ..repro.service import ReproError, get_repro_service, research_project_id
from ..storage.repro_memory_tables import ResearchExperimentTable
from .proposal_service import ProposalError, ProposalService


class ExperimentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    example: Literal["bandit", "coverage"] | None = None
    spec: dict | None = None
    request_id: str = Field(pattern=r"^[A-Za-z0-9_:-]{1,100}$")

    @model_validator(mode="after")
    def one_spec(self):
        if (self.example is None) == (self.spec is None):
            raise ValueError("choose one example or provide a proposal")
        return self


class ExperimentEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_revision: int = Field(ge=1)
    spec: dict


class ExperimentPrepare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)


class ExperimentBinding(ExperimentPrepare):
    run_id: str = Field(pattern=r"^[a-z0-9]{1,40}$")
    plan_version: int = Field(ge=1)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


_KEY_FIELDS = ("question", "context", "hypothesis", "comparison", "metric", "constraints")
_TERMINAL = {"done", "failed", "cancelled", "interrupted", "blocked", "stale"}


def _conditions(draft: dict) -> dict:
    fields = draft.get("fields", {})
    return {field: " ".join(persistence.clean_text(fields.get(field, {}).get("value", "")).split())
            for field in _KEY_FIELDS}


def _experiment_spec(value: dict):
    from ..repro.research_examples import StudySpec

    try:
        spec = StudySpec.model_validate(value)
    except ValueError as exc:
        raise ProposalError("EXPERIMENT_SPEC_INVALID", "实验提案格式不完整，请核对问题、方法和参数。") from exc
    dumped = spec.model_dump(mode="json")
    if persistence.scrub(dumped) != dumped:
        raise ProposalError("EXPERIMENT_SPEC_INVALID", "请移除实验提案里的凭据或敏感信息。")
    return spec


def _read_result(run: persistence.HistoricalRun) -> dict | None:
    result = run.snapshot.get("research_result")
    if not result or run.snapshot.get("status") != "done":
        return None
    evidence = result["evidence"]
    step = next((item for item in run.snapshot.get("steps", []) if item["id"] == evidence["step_id"]), None)
    if step is None:
        return None
    ref = (step.get("logs") or {}).get("stdout", {})
    if ref.get("sha256") != evidence["sha256"] or persistence.read_verified_log(
        run.workspace, step["id"], "stdout", ref, 262_144,
    ) is None:
        return None
    return result


def _run_view(run: persistence.HistoricalRun) -> dict:
    raw = run.snapshot
    plan = raw.get("plan") or {}
    result = _read_result(run)
    verification = raw.get("verification") or {}
    step = next((item for item in reversed(raw.get("steps", [])) if item.get("kind") == "command"), None)
    verification_note = verification.get("reason") if raw["status"] in _TERMINAL and result is None else None
    return {
        "id": raw["id"], "attempt": raw["attempt"], "status": raw["status"],
        "stage": raw.get("stage"), "plan_version": plan.get("version"), "plan_hash": plan.get("hash"),
        "blockers": plan.get("blockers", []), "previous_run_id": plan.get("previous_run_id"),
        "command": ["python", *((plan.get("target") or {}).get("argv") or [])[1:]],
        "python_version": ((plan.get("environment") or {}).get("python") or {}).get("version"),
        "command_seconds": plan.get("authorization", {}).get("command_seconds", COMMAND_SECONDS),
        "preflight_seconds": plan.get("authorization", {}).get("preflight_seconds", PREFLIGHT_SECONDS),
        "can_recover": raw.get("can_recover", False),
        "can_cancel": raw["status"] in {"preparing", "running"},
        "recovery_candidate_id": raw.get("recovery_candidate_id"), "finished": raw.get("finished"),
        "active_seconds": raw.get("active_s", 0), "executed_step_id": (step or {}).get("id"),
        "error": public_text(raw.get("error") or verification_note or "") or None,
        "evidence_missing": bool(raw.get("research_result") and not result),
        "result": result,
    }


class ResearchExperiments:
    def __init__(self, session: Session):
        self.session = session
        self.proposals = ProposalService(session)

    def _row(self, cid: str, experiment_id: str) -> ResearchExperimentTable:
        row = self.session.get(ResearchExperimentTable, experiment_id)
        if row is None or row.conversation_id != cid:
            raise ProposalError("NOT_FOUND", "找不到这份实验提案。")
        return row

    def _version(self, cid: str, experiment_id: str, revision: int) -> dict:
        for version in self._row(cid, experiment_id).versions:
            if version["revision"] == revision:
                return version
        self._missing_version()

    @staticmethod
    def _missing_version():
        raise ProposalError("EXPERIMENT_CHANGED", "这份实验方案已变动，请刷新后核对版本。")

    def list(self, cid: str) -> dict:
        from ..repro.research_examples import EXAMPLES, review

        proposal = self.proposals.require(cid)
        draft = self.proposals.research_draft(cid)
        rows = self.session.exec(select(ResearchExperimentTable).where(ResearchExperimentTable.conversation_id == cid)
                                 .order_by(ResearchExperimentTable.created_at, ResearchExperimentTable.id)).all()
        return {
            "experiments": self._views(rows, draft), "budget": budget(self.session, cid),
            "examples": [{"id": key, "spec": spec, "review": review(_experiment_spec(spec))} for key, spec in EXAMPLES.items()],
            "discussion": proposal.state.get("mode") == "discussion",
        }

    @staticmethod
    def _views(rows, draft: dict) -> list[dict]:
        if not rows:
            return []
        runs_by_project = persistence.research_runs(rows[0].conversation_id)
        current = _conditions(draft)
        result = []
        for row in rows:
            versions = []
            for version in row.versions:
                project_id = research_project_id(row.id, version["revision"])
                runs = [_run_view(run) for run in runs_by_project.get(project_id, [])
                        if (run.snapshot.get("plan") or {}).get("research_study", {}).get("experiment_id") == row.id]
                changes = {key: {"before": before, "after": current[key]} for key, before in version["research"].items()
                           if before != current[key]}
                versions.append({**version, "runs": runs, "differences": changes})
            last = versions[-1]
            status = last["runs"][-1]["status"] if last["runs"] else (
                "needs_input" if last["review"]["blockers"] else "draft")
            result.append({"id": row.id, "revision": row.revision, "created_at": row.created_at.isoformat(),
                           "versions": versions, "status": status})
        return result

    def get(self, cid: str, experiment_id: str) -> dict:
        return self._views([self._row(cid, experiment_id)], self.proposals.research_draft(cid))[0]

    @staticmethod
    def _new_version(spec, draft: dict, revision: int, message_id: str | None) -> dict:
        from ..repro.research_examples import describe_preparation, review

        check = review(spec)
        return {"revision": revision, "spec": spec.model_dump(mode="json"), "research_version": draft["version"],
                "research": _conditions(draft), "message_id": message_id, "review": check,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "preparation": None if check["blockers"] else describe_preparation(spec)}

    def create(self, cid: str, body: ExperimentCreate, *, message_id: str | None = None,
               frozen_draft: dict | None = None, validate_complete: bool = False) -> dict:
        from ..repro.research_examples import EXAMPLES

        self.proposals.ensure_editable(cid)
        draft = self.proposals.research_draft(cid) if frozen_draft is None else frozen_draft
        spec = _experiment_spec(EXAMPLES[body.example] if body.example else body.spec)
        experiment_id = persistence.canonical_hash({"cid": cid, "request_id": body.request_id})[:24]
        request_hash = persistence.canonical_hash({"example": body.example} if body.example else spec.model_dump(mode="json"))
        if self.session.get(ResearchExperimentTable, experiment_id) is None:
            version = self._new_version(spec, draft, 1, message_id)
            blockers = version["review"]["blockers"]
            if validate_complete and blockers and self._has_all_conditions(spec, version["review"]):
                raise ProposalError(
                    "EXPERIMENT_PARAMETERS_INVALID", "；".join(blockers),
                    "No proposal has been saved. Correct the listed settings once and update the rationale if the user "
                    "delegated those choices. If a user requirement conflicts, explain the limit and ask what to change.",
                )
            self.session.add(ResearchExperimentTable(id=experiment_id, conversation_id=cid,
                                                     request_hash=request_hash, versions=[version]))
            try:
                self.session.commit()
            except IntegrityError:
                self.session.rollback()
        if self._row(cid, experiment_id).request_hash != request_hash:
            raise ProposalError("EXPERIMENT_CHANGED", "这次提交已关联另一份提案，请刷新列表。")
        return self.get(cid, experiment_id)

    @staticmethod
    def _has_all_conditions(spec, review: dict) -> bool:
        if not spec.baseline or not spec.method:
            return False
        keys = set(review["settings_labels"])
        if spec.domain == "bandit":
            methods = {spec.baseline, spec.method}
            if "adaptive_window" not in methods:
                keys -= {"short_window", "drift_threshold"}
            if not methods.intersection({"fixed_window", "adaptive_window"}):
                keys.discard("window")
        return keys <= spec.settings.keys()

    def revise(self, cid: str, experiment_id: str, body: ExperimentEdit) -> dict:
        self.proposals.ensure_editable(cid)
        row = self._row(cid, experiment_id)
        if row.revision != body.base_revision:
            self._missing_version()
        spec = _experiment_spec(body.spec)
        draft = self.proposals.research_draft(cid)
        if len(row.versions) >= 20:
            raise ProposalError("EXPERIMENT_CHANGED", "本提案已保存 20 个版本，可以新建提案继续。")
        previous = row.versions[-1]
        version = self._new_version(spec, draft, row.revision + 1, previous.get("message_id"))
        if all(previous[key] == version[key] for key in ("spec", "research", "review", "preparation")):
            return self.get(cid, experiment_id)
        changed = self.session.execute(update(ResearchExperimentTable).where(
            ResearchExperimentTable.id == row.id, ResearchExperimentTable.revision == body.base_revision,
        ).values(revision=version["revision"], versions=[*row.versions, version])).rowcount
        if changed != 1:
            self.session.rollback()
            self._missing_version()
        self.session.commit()
        return self.get(cid, experiment_id)

    async def prepare(self, cid: str, experiment_id: str, revision: int) -> dict:
        from ..repro.research_examples import prepare

        self.proposals.ensure_editable(cid)
        version = self._version(cid, experiment_id, revision)
        spec = _experiment_spec(version["spec"])
        if evaluation_changed(self.session, cid, version["review"].get("protocol")):
            raise ProposalError(EVALUATION_REUSED, EVALUATION_REUSED_MESSAGE)
        self.session.rollback()

        def import_reviewed_source():
            try:
                setup = prepare(spec)
            except ValueError as exc:
                raise ProposalError("EXPERIMENT_BLOCKED", "实验仍有待确认条件，请先补齐提案。") from exc
            if setup["preparation"] != version["preparation"]:
                raise ProposalError("EXPERIMENT_CHANGED", "实验代码或评估条件已变动，请生成并审阅新版本。")
            store = get_repro_service().sources()
            if setup.get("generated_files", {}).keys() != {"variant.py"}:
                raise ProposalError("EXPERIMENT_BLOCKED", "实验未生成可审阅的变体文件。")
            store.root.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".research-prepare-", dir=store.root.parent) as workspace:
                source_path = Path(workspace) / "research"
                shutil.copytree(setup["source_dir"], source_path, ignore=shutil.ignore_patterns("__pycache__"))
                (source_path / "variant.py").write_bytes(setup["generated_files"]["variant.py"].encode("utf-8"))
                source = store.preview(source_path)
                expected_hashes = setup["preparation"]["source_hashes"]
                actual_hashes = {item["path"]: item["sha256"] for item in source["entries"] if item["type"] == "file"}
                if actual_hashes != expected_hashes:
                    raise ProposalError("EXPERIMENT_CHANGED", "固定的实验文件与待审阅版本不一致。")
                imported = store.import_source(source["preview_id"], source["manifest_hash"])
            return imported["source_id"], setup["target"]

        if persistence.get(research_project_id(experiment_id, revision)) is None:
            source_id, target = await asyncio.to_thread(import_reviewed_source)
            await get_repro_service().create_planned(source_id, notebook_id=cid, approval_mode="reviewed_plan",
                                                    verification_target=target, research_study={
                "experiment_id": experiment_id, "revision": revision, "spec": version["spec"],
                "research_version": version["research_version"], "assessment": version["review"],
            })
        return self.get(cid, experiment_id)

    async def act(self, cid: str, experiment_id: str, action: str, body: ExperimentBinding) -> dict:
        self.proposals.ensure_editable(cid)
        self._version(cid, experiment_id, body.revision)
        self.session.rollback()
        repro = get_repro_service()
        run = repro.get(body.run_id)
        data = run.to_dict()
        plan = data.get("plan") or {}
        study = plan.get("research_study") or {}
        if (plan.get("notebook_id") != cid or study.get("experiment_id") != experiment_id
                or study.get("revision") != body.revision):
            raise ProposalError("NOT_FOUND", "这次运行不属于当前实验方案。")
        if (plan.get("version"), plan.get("hash")) != (body.plan_version, body.plan_hash):
            self._missing_version()

        binding = (body.run_id, body.plan_version, body.plan_hash)
        if action == "approve":
            await asyncio.to_thread(repro.approve, *binding)
        elif action == "start" and data["status"] not in _TERMINAL | {"preparing", "running"}:
            try:
                await repro.execute(*binding)
            except ReproError as exc:
                if exc.code != "RUN_BUSY" or repro.get(body.run_id).to_dict()["status"] not in _TERMINAL | {"preparing", "running"}:
                    raise
        elif action == "recover":
            await repro.recover(*binding)
        elif action == "cancel":
            repro.cancel(body.run_id)
        return self.get(cid, experiment_id)

    def result_context(self, cid: str, preferred_runs: set[str] | None = None) -> list[dict]:
        from ..repro.research_examples import StudySpec

        rows = self.session.exec(select(ResearchExperimentTable).where(ResearchExperimentTable.conversation_id == cid)
                                 .order_by(ResearchExperimentTable.created_at.desc())).all()
        preferred_runs = preferred_runs or set()
        output = []
        for experiment in self._views(rows, self.proposals.research_draft(cid)):
            for version in reversed(experiment["versions"]):
                for run in reversed(version["runs"]):
                    if run["status"] not in _TERMINAL:
                        continue
                    spec = StudySpec.model_validate(version["spec"])
                    result = run["result"]
                    omitted = {"methods", "seeds"}
                    if run["id"] not in preferred_runs:
                        omitted.add("samples")
                    output.append({"run_id": run["id"], "title": spec.title, "study_question": spec.question,
                                   "status": run["status"], "revision": version["revision"],
                                   "research_differences": version["differences"],
                                   "purpose": spec.purpose, "settings": version["review"]["settings"],
                                   "evidence_id": f"research-run:{run['id']}:{result['evidence']['step_id']}" if result else None,
                                   "result": {**{key: value for key, value in result.items() if key not in omitted},
                                              "methods": [{key: value for key, value in method.items() if key != "values"}
                                                          for method in result["methods"]]} if result else None,
                                   "reason": run["error"]})
        return sorted(output, key=lambda row: row["run_id"] not in preferred_runs)[:5]
