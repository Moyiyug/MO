"""开题 (proposal) API. A proposal is a notebook conversation with kind="proposal".

User actions (label, checkpoint, choose, resolve, contract edits, advance with force, derive)
live here; the mentor model drives the same ProposalService through proposal.* tools.
"""

from __future__ import annotations

import copy
import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from ..models.agent import ConversationCreateRequest
from ..models.experiment_design import ExperimentDesign
from ..models.research_brief import BriefPatch, ResearchBrief
from ..models.research_draft import ResearchPatch, ResearchUndo
from ..repro.service import ReproError
from ..repro.sources import SourceError
from ..services.conversation_service import ConversationService
from ..services.proposal_service import ProposalError, ProposalService
from ..services.research_brief import ResearchBriefService
from ..services.research_experiments import (
    ExperimentBinding, ExperimentCreate, ExperimentEdit, ExperimentPrepare, ResearchExperiments,
)
from ..services.task_service import TaskService
from ..storage.db import get_session
from .conversations import get_conversation_service_dependency

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


class ProposalCreate(BaseModel):
    seed: str = Field(default="", max_length=2000)
    title: str | None = Field(default=None, max_length=120)
    depth: Literal["fast", "deep"] = "fast"
    mode: Literal["guided", "discussion"] = "guided"


class AnswerItem(BaseModel):
    id: str = Field(min_length=1, max_length=20)
    answer: str = Field(default="", max_length=600)


class AnswersBody(BaseModel):
    answers: list[AnswerItem] = Field(min_length=1, max_length=10)


class LabelBody(BaseModel):
    label: Literal["interested", "irrelevant", "confusing"] | None = None


class AdvanceBody(BaseModel):
    force: bool = False


class BackBody(BaseModel):
    stage: Literal["intake", "landscape", "converge", "vet"]


class DepthBody(BaseModel):
    depth: Literal["fast", "deep"]


class CheckpointBody(BaseModel):
    node_id: str = Field(min_length=1, max_length=20)
    choice: int | None = Field(default=None, ge=0, le=4)


class ResolveBody(BaseModel):
    resolution: Literal["accepted", "rebutted", "assumption"]


class ContractPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    research_question: str | None = Field(default=None, max_length=400)
    scope: list[str] | None = None
    inclusion_criteria: list[str] | None = None
    exclusion_criteria: list[str] | None = None
    success_criteria: list[str] | None = None
    assumptions: list[str] | None = None
    unknowns: list[str] | None = None
    must_cover: list[str] | None = None
    experiment_design: ExperimentDesign | None = None
    experiment_design_required: bool = False


class DeriveBody(BaseModel):
    proposal_ids: list[str] = Field(min_length=1, max_length=4)


def _err(exc: ProposalError) -> JSONResponse:
    code = 404 if exc.code in ("NOT_FOUND", "NO_PROPOSAL") else 409 if exc.code in (
        "WRONG_STAGE", "GATE_NOT_MET", "DEPTH_DOWNGRADE", "FRONTIER_OPEN", "LAST_STAGE",
        "EXPERIMENT_DESIGN_BLOCKED", "EXPERIMENT_DESIGN_NEEDS_INFORMATION", "PROPOSAL_ARCHIVED", "PROPOSAL_BUSY",
        "EXPERIMENT_CHANGED", "EXPERIMENT_BLOCKED", "RESEARCH_CONFLICT", "RESEARCH_VERSION_MISMATCH", "RESEARCH_EVALUATION_REUSED",
        "BRIEF_CONFLICT",
    ) else 422
    return JSONResponse(status_code=code, content={"error": exc.code, "detail": exc.message, "resolution": exc.resolution})


def public_view(service: ProposalService, cid: str) -> dict[str, Any]:
    """User view: an unanswered checkpoint does not ship its answer key."""
    view = copy.deepcopy(service.view(service.require(cid)))
    for node in view.get("knowledge_map", {}).get("nodes", []):
        if not node.get("attempts"):
            node["question"] = {k: v for k, v in node["question"].items() if k not in ("answer_index", "explain")}
    return view


def _act(session: Session, cid: str, fn) -> Any:
    service = ProposalService(session)
    try:
        service.ensure_editable(cid)
        extra = fn(service)
    except ProposalError as exc:
        return _err(exc)
    out = public_view(service, cid)
    if extra is not None:
        out["result"] = extra
    return out


@router.get("")
def list_proposals(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    from ..storage.agent_tables import ConversationTable

    service = ProposalService(session)
    out = []
    for row in service.list():
        conv = session.get(ConversationTable, row.conversation_id)
        if conv is None or conv.status == "archived":
            continue
        out.append({
            "id": row.id, "conversation_id": row.conversation_id, "title": conv.title or row.seed[:40] or "未命名开题",
            "stage": row.stage, "depth": row.depth, "seed": row.seed[:200],
            "mode": row.state.get("mode", "guided"),
            "direction": next((d["title"] for d in row.state.get("directions", []) if d["id"] == row.state.get("chosen_direction")), None),
            "task_count": sum(1 for t in row.state.get("task_proposals", []) if t.get("task_id")),
            "updated_at": row.updated_at.isoformat(),
        })
    return out


@router.post("", status_code=201)
def create_proposal(
    body: ProposalCreate,
    session: Session = Depends(get_session),
    conversations: ConversationService = Depends(get_conversation_service_dependency),
):
    title = (body.title or "").strip() or ("开题：" + body.seed.strip()[:24] if body.seed.strip() else "新开题")
    conv = conversations.create(ConversationCreateRequest(title=title))
    service = ProposalService(session)
    try:
        service.create(conv.id, seed=body.seed, depth=body.depth, mode=body.mode)
    except ProposalError as exc:
        return _err(exc)
    return public_view(service, conv.id)


@router.get("/{cid}")
def get_proposal(cid: str, session: Session = Depends(get_session)):
    service = ProposalService(session)
    try:
        return public_view(service, cid)
    except ProposalError as exc:
        return _err(exc)


@router.get("/by-project/{project_id}")
def get_proposal_source(project_id: str, session: Session = Depends(get_session)):
    try:
        return {"conversation_id": ProposalService(session).source_conversation_id(project_id)}
    except ProposalError as exc:
        return _err(exc)


@router.delete("/{cid}", status_code=204)
def delete_proposal(cid: str, session: Session = Depends(get_session)) -> Response:
    try:
        ProposalService(session).archive(cid)
    except ProposalError as exc:
        return _err(exc)
    return Response(status_code=204)


@router.post("/{cid}/answers")
def answer(cid: str, body: AnswersBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.record_answers(cid, [a.model_dump() for a in body.answers]))


@router.patch("/{cid}/research")
def edit_research(cid: str, body: ResearchPatch, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.patch_research(cid, body))


@router.post("/{cid}/research/undo")
def undo_research(cid: str, body: ResearchUndo, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.undo_research(cid, body))


@router.get("/{cid}/research/guide/{topic}")
def read_research_guide(cid: str, topic: str, session: Session = Depends(get_session)):
    from ..repro.research_examples.guides import GUIDES

    proposal = ProposalService(session).get(cid)
    if proposal is None or proposal.state.get("mode") != "discussion" or topic not in GUIDES:
        return _err(ProposalError("NOT_FOUND", "找不到这份内置方法说明。"))
    return GUIDES[topic]


@router.get("/{cid}/brief", response_model=ResearchBrief)
def read_brief(cid: str, session: Session = Depends(get_session)):
    try:
        return ResearchBriefService(session).get(cid)
    except ProposalError as exc:
        return _err(exc)


@router.post("/{cid}/brief/refresh", response_model=ResearchBrief)
def refresh_brief(cid: str, session: Session = Depends(get_session)):
    try:
        return ResearchBriefService(session).refresh(cid)
    except ProposalError as exc:
        return _err(exc)


@router.patch("/{cid}/brief", response_model=ResearchBrief)
def edit_brief(cid: str, body: BriefPatch, session: Session = Depends(get_session)):
    try:
        return ResearchBriefService(session).patch(cid, body)
    except ProposalError as exc:
        return _err(exc)


@router.get("/{cid}/experiments")
def list_experiments(cid: str, session: Session = Depends(get_session)):
    try:
        return ResearchExperiments(session).list(cid)
    except ProposalError as exc:
        return _err(exc)


@router.post("/{cid}/experiments")
def create_experiment(cid: str, body: ExperimentCreate, session: Session = Depends(get_session)):
    try:
        return ResearchExperiments(session).create(cid, body)
    except ProposalError as exc:
        return _err(exc)


@router.patch("/{cid}/experiments/{experiment_id}")
def edit_experiment(cid: str, experiment_id: str, body: ExperimentEdit, session: Session = Depends(get_session)):
    try:
        return ResearchExperiments(session).revise(cid, experiment_id, body)
    except ProposalError as exc:
        return _err(exc)


@router.post("/{cid}/experiments/{experiment_id}/prepare")
async def prepare_experiment(cid: str, experiment_id: str, body: ExperimentPrepare, session: Session = Depends(get_session)):
    try:
        return await ResearchExperiments(session).prepare(cid, experiment_id, body.revision)
    except ProposalError as exc:
        return _err(exc)
    except (ReproError, SourceError) as exc:
        from ..repro.routes import _err as repro_error

        return repro_error(exc)


@router.post("/{cid}/experiments/{experiment_id}/{action}")
async def act_on_experiment(cid: str, experiment_id: str, action: Literal["approve", "start", "recover", "cancel"],
                            body: ExperimentBinding, session: Session = Depends(get_session)):
    try:
        return await ResearchExperiments(session).act(cid, experiment_id, action, body)
    except ProposalError as exc:
        return _err(exc)
    except (ReproError, SourceError) as exc:
        from ..repro.routes import _err as repro_error

        return repro_error(exc)


@router.post("/{cid}/landscape/{item_id}/label")
def label(cid: str, item_id: str, body: LabelBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.label_landscape(cid, item_id, body.label))


@router.post("/{cid}/advance")
def advance(cid: str, body: AdvanceBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.advance(cid, force=body.force))


@router.post("/{cid}/back")
def back(cid: str, body: BackBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.go_back(cid, body.stage))


@router.post("/{cid}/depth")
def depth(cid: str, body: DepthBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.upgrade_depth(cid, body.depth))


@router.post("/{cid}/checkpoint")
def checkpoint(cid: str, body: CheckpointBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.answer_checkpoint(cid, body.node_id, body.choice))


class GuidedOfferBody(BaseModel):
    decision: Literal["accept", "decline"]


@router.post("/{cid}/guided-offer")
def guided_offer(cid: str, body: GuidedOfferBody, session: Session = Depends(get_session)):
    """User accepts or declines a pending 引导学习 handoff proposed by the mentor."""
    return _act(session, cid, lambda s: s.resolve_guided_offer(cid, body.decision))


@router.post("/{cid}/directions/{direction_id}/choose")
def choose(cid: str, direction_id: str, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.choose_direction(cid, direction_id))


@router.post("/{cid}/critiques/{critique_id}/resolve")
def resolve(cid: str, critique_id: str, body: ResolveBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.resolve_critique(cid, critique_id, body.resolution))


@router.patch("/{cid}/contract")
def patch_contract(cid: str, body: ContractPatch, session: Session = Depends(get_session)):
    fields = body.model_dump(exclude_none=True, exclude={"experiment_design", "experiment_design_required"})
    return _act(session, cid, lambda s: s.draft_contract(
        cid, fields, by_user=True, experiment_design=body.experiment_design,
        experiment_design_required=body.experiment_design_required,
    ))


@router.post("/{cid}/derive")
async def derive(cid: str, body: DeriveBody, session: Session = Depends(get_session)):
    try:
        service = ProposalService(session)
        service.ensure_editable(cid)
        service.check_derivation(cid)
    except ProposalError as exc:
        return _err(exc)
    discovered = await _discover_for_unseeded(session, cid, body.proposal_ids)
    return _act(session, cid, lambda s: s.derive_tasks(cid, body.proposal_ids, task_service=TaskService(session), discovered=discovered))


async def _discover_for_unseeded(session: Session, cid: str, ids: list[str]) -> dict[str, list[str]]:
    """paper_only proposals with no seed and no scanned paper get a bounded paper search by goal,
    so the derived task never starts from zero sources (real run: empty report)."""
    from ..services.proposal_service import _CODE_HOST, _seed_papers

    try:
        row = ProposalService(session).require(cid)
    except Exception:  # noqa: BLE001
        return {}
    state, seed = copy.deepcopy(row.state), row.seed
    session.rollback()
    if _seed_papers(state):
        return {}
    out: dict[str, list[str]] = {}
    for t in state.get("task_proposals") or []:
        if t["id"] not in ids or t.get("task_id") or t.get("research_mode") != "paper_only" or any(
            not _CODE_HOST.search(str(u)) for u in t.get("paper_urls") or []
        ):
            continue
        try:
            from ..adapters.model_gateway.gateway import get_model_gateway
            from ..services.notebook_discover import discover_papers

            items, _note = await discover_papers(t["goal"][:300], [seed], gateway=get_model_gateway(), limit=8)
            out[t["id"]] = [str(i.get("url")) for i in items if i.get("url")]
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("derive paper discovery failed")
            out[t["id"]] = []
    return out
