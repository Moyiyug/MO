"""Execute the reviewed research target through the existing Repro runner and evidence ledger."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlmodel import Session, select

from ..kernel.tools.schema import ToolContext, ToolError
from ..storage.agent_tables import ConversationTable, ProposalEventTable, ProposalProjectTable
from ..storage.repro_memory_tables import ReproCheckpointTable, ReproProjectTable, ReproRunTable
from . import persistence
from .research_examples import TIMEOUT_SECONDS
from .tools import RunVerifyArgs, repro_tools
from .verification import evaluate_target, target_of

if TYPE_CHECKING:
    from .service import ReproRun


COMMAND_SECONDS = TIMEOUT_SECONDS
PREFLIGHT_SECONDS = 15
ATTEMPT_SECONDS = COMMAND_SECONDS + PREFLIGHT_SECONDS
MAX_ATTEMPTS = 8
MAX_RESERVED_SECONDS = ATTEMPT_SECONDS * MAX_ATTEMPTS
_EVENT = "research_execution_claimed"
EVALUATION_REUSED = "RESEARCH_EVALUATION_REUSED"
EVALUATION_REUSED_MESSAGE = "该评估种子已用于另一份方案。调整参数时请选探索，或为新一轮评估使用新的种子。"


def _evaluation(protocol: dict | None) -> dict | None:
    if not protocol or protocol.get("purpose") != "evaluation":
        return None
    return {"domain": protocol["domain"], "seed": protocol["settings"]["seed"], "spec_hash": protocol["spec_hash"]}


def _reuses_evaluation(current: dict, previous: dict | None) -> bool:
    return bool(previous and previous["domain"] == current["domain"] and previous["seed"] == current["seed"]
                and previous["spec_hash"] != current["spec_hash"])


def evaluation_changed(session: Session, cid: str, protocol: dict | None) -> bool:
    current = _evaluation(protocol)
    if current is None:
        return False
    claims = session.exec(select(ProposalEventTable.payload).where(
        ProposalEventTable.conversation_id == cid, ProposalEventTable.kind == _EVENT,
    ))
    if any(_reuses_evaluation(current, item.get("evaluation")) for item in claims):
        return True
    # Earlier attempts stored their approved protocol in the Repro checkpoint only.
    stored = ReproCheckpointTable.snapshot["plan"]["research_study"]["assessment"]["protocol"]
    legacy = session.exec(select(stored).select_from(ReproCheckpointTable)
                          .join(ReproRunTable, ReproRunTable.id == ReproCheckpointTable.run_id)
                          .join(ReproProjectTable, ReproProjectTable.id == ReproRunTable.project_id)
                          .where(ReproProjectTable.notebook_id == cid, ReproRunTable.status == "done",
                                 stored["purpose"].as_string() == "evaluation"))
    return any(_reuses_evaluation(current, _evaluation(protocol)) for protocol in legacy)


def budget(session: Session, cid: str) -> dict:
    reservations = session.exec(select(ProposalEventTable.payload).where(
        ProposalEventTable.conversation_id == cid, ProposalEventTable.kind == _EVENT,
    )).all()
    return {"attempts": len(reservations), "max_attempts": MAX_ATTEMPTS,
            "seconds": sum(item["seconds"] for item in reservations), "max_seconds": MAX_RESERVED_SECONDS}


def reserve_attempt(session: Session, plan: dict, run_id: str) -> bool:
    """Called inside the existing execution-claim transaction, serialized by its write lock."""
    cid = plan["notebook_id"]
    project = session.exec(select(ProposalProjectTable).where(ProposalProjectTable.conversation_id == cid)).first()
    conversation = session.get(ConversationTable, cid)
    if project is None or conversation is None or conversation.status == "archived":
        return False
    progress = budget(session, cid)
    authorization = plan["authorization"]
    seconds = authorization.get("command_seconds", COMMAND_SECONDS) + authorization.get("preflight_seconds", PREFLIGHT_SECONDS)
    if progress["attempts"] >= MAX_ATTEMPTS or progress["seconds"] + seconds > MAX_RESERVED_SECONDS:
        return False
    protocol = plan["research_study"]["assessment"].get("protocol")
    if evaluation_changed(session, cid, protocol):
        from .service import ReproError

        raise ReproError(EVALUATION_REUSED, EVALUATION_REUSED_MESSAGE)
    receipt = {"run_id": run_id, "seconds": seconds}
    if evaluation := _evaluation(protocol):
        receipt["evaluation"] = evaluation
    session.add(ProposalEventTable(id=f"research-start-{run_id}", project_id=project.id,
                                  conversation_id=cid, stage=project.stage, kind=_EVENT,
                                  payload=receipt))
    return True


async def run_reviewed_study(run: ReproRun) -> None:
    from .research_examples import StudySpec, read_result

    target = target_of(run)
    plan = run.plan or {}
    context = plan["research_study"]
    assert target is not None and target.argv is not None and run.session is not None
    if (plan["authorization"].get("approved_command") != {"argv": target.argv, "cwd": target.cwd}
            or target.env_refs):
        raise ToolError("RESEARCH_TARGET_NOT_APPROVED", "当前批准没有绑定这条实验命令。")
    run.flow.enter("setup")
    run.status = "running"
    run.start_timer()
    run.on_stage("setup", "正在运行已审阅的研究实验")
    command = RunVerifyArgs(argv=target.argv, cwd=target.cwd,
                            timeout_s=plan["authorization"].get("command_seconds", COMMAND_SECONDS),
                            purpose="执行批准的评估协议，并保留原始结果")
    tool = next(spec for spec in repro_tools() if spec.name == "run_and_verify")
    call = SimpleNamespace(id=uuid4().hex, arguments=command.model_dump())
    try:
        # Keep the existing permission gate and sandbox, and stop on a denial instead of
        # offering a broader grant for this bounded experiment.
        if run.gate.table.base.decide(tool.name, tool.effect, command.model_dump())[0] != "allow":
            raise ToolError("RESEARCH_TARGET_DENIED", "当前运行规则不允许这条实验命令。")
        denied = await asyncio.wait_for(run.gate(run.session, tool, command, call), 3)
        if denied:
            raise denied
        services = {key: value for key, value in run.session.services.items() if key != "approvals"}
        if run.control is not None:
            services["cancel_token"] = run.control.token
        await tool.handler(ToolContext(run.session.id, call.id, str(run.workspace), services), command)
    finally:
        run.settle_timer()

    run.verification = evaluate_target(run)
    if run._cancel_requested:
        run.status = "cancelled"
        return
    step = run.steps[-1]
    stdout = persistence.read_verified_log(run.workspace, step["id"], "stdout", step.get("logs", {}).get("stdout", {}), 262_144)
    result = (read_result(stdout.decode("utf-8", errors="replace"), StudySpec.model_validate(context["spec"]),
                          expected=context.get("assessment"))
              if stdout and run.verification.get("target_verified") else None)
    if result is None:
        run.error_code = "EXPERIMENT_EVIDENCE_INCOMPLETE"
        run.finish("not_reproduced", "运行未通过结果协议校验。查看执行记录以定位原因。", [], None)
        run.status = "failed"
        return
    run.research_result = {**result, "evidence": {"step_id": step["id"], "stream": "stdout",
                                                  "sha256": step["logs"]["stdout"]["sha256"]}}
    run.flow.enter("experiment")
    run.flow.enter("report")
    run.finish("reproduced", "已取得可核对的实验观测。结果适用于批准的模拟条件。", [], None)
    run.status = "done"
