"""开题 (proposal) API. A proposal is a notebook conversation with kind="proposal".

User actions (label, checkpoint, choose, resolve, contract edits, advance with force, derive)
live here; the mentor model drives the same ProposalService through proposal.* tools.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..models.agent import ConversationCreateRequest
from ..services.conversation_service import ConversationService
from ..services.proposal_service import ProposalError, ProposalService
from ..services.task_service import TaskService
from ..storage.db import get_session
from .conversations import get_conversation_service_dependency

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


class ProposalCreate(BaseModel):
    seed: str = Field(default="", max_length=2000)
    title: str | None = Field(default=None, max_length=120)
    depth: Literal["fast", "deep"] = "fast"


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
    research_question: str | None = Field(default=None, max_length=400)
    scope: list[str] | None = None
    inclusion_criteria: list[str] | None = None
    exclusion_criteria: list[str] | None = None
    success_criteria: list[str] | None = None
    assumptions: list[str] | None = None
    unknowns: list[str] | None = None
    must_cover: list[str] | None = None


class DeriveBody(BaseModel):
    proposal_ids: list[str] = Field(min_length=1, max_length=4)


def _err(exc: ProposalError) -> JSONResponse:
    code = 404 if exc.code in ("NOT_FOUND", "NO_PROPOSAL") else 409 if exc.code in ("WRONG_STAGE", "GATE_NOT_MET", "DEPTH_DOWNGRADE", "FRONTIER_OPEN", "LAST_STAGE") else 422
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
        service.create(conv.id, seed=body.seed, depth=body.depth)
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


@router.post("/{cid}/answers")
def answer(cid: str, body: AnswersBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.record_answers(cid, [a.model_dump() for a in body.answers]))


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


@router.post("/{cid}/directions/{direction_id}/choose")
def choose(cid: str, direction_id: str, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.choose_direction(cid, direction_id))


@router.post("/{cid}/critiques/{critique_id}/resolve")
def resolve(cid: str, critique_id: str, body: ResolveBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.resolve_critique(cid, critique_id, body.resolution))


@router.patch("/{cid}/contract")
def patch_contract(cid: str, body: ContractPatch, session: Session = Depends(get_session)):
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    return _act(session, cid, lambda s: s.draft_contract(cid, fields, by_user=True))


@router.post("/{cid}/derive")
def derive(cid: str, body: DeriveBody, session: Session = Depends(get_session)):
    return _act(session, cid, lambda s: s.derive_tasks(cid, body.proposal_ids, task_service=TaskService(session)))
