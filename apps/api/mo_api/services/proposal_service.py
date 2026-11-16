"""开题项目 (research proposal) stage machine.

The mentor model never moves the project by itself: every change goes through a tool here, and
the code checks stage, round caps, question counts, references and gates. A rejected call raises
``ProposalError`` and is logged (kind="tool", ok=False) so call correctness can be measured.

Stages: intake → landscape → converge → vet → contract. Depth (fast | deep) is frozen at creation
and can only be upgraded.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, inspect, update
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from ..models.agent import ConversationStatus
from ..models.experiment_design import DesignIssue, ExperimentDesign, ExperimentReview
from ..models.research_draft import ProposalMode, ResearchPatch, ResearchUndo
from ..storage.agent_repository import ActiveTurnConflict, AgentRecordNotFound, AgentRepository
from ..storage.agent_tables import (
    ConversationMessageTable, ConversationTable, NotebookSourceChunkTable, NotebookSourceTable,
    ProposalEventTable, ProposalProjectTable,
)
from .experiment_design import (
    DesignSource, declared_base_capacity, design_fingerprint, design_needs_confirmation,
    review_experiment_design, structured_source_conditions,
)
from .research_draft import FIELD_LABELS, ResearchActor, initial_draft, patch_draft, read_draft, undo_draft

STAGES = ("intake", "landscape", "converge", "vet", "contract")
STAGE_ZH = {"intake": "起点", "landscape": "全景", "converge": "收敛", "vet": "质询", "contract": "契约"}
DEPTH = {
    "fast": {"stage_rounds": 2, "total_rounds": 8, "per_round": 5, "directions": (2, 3), "papers": 10, "repos": 5, "checkpoint_per_gap": 4, "why_followups": False},
    "deep": {"stage_rounds": 4, "total_rounds": 16, "per_round": 7, "directions": (3, 4), "papers": 25, "repos": 10, "checkpoint_per_gap": 6, "why_followups": True},
}
LANDSCAPE_LABELS = ("interested", "irrelevant", "confusing")
CRITIQUE_KINDS = ("novelty", "feasibility", "falsifiability", "scope", "contrarian")
CONTRACT_FIELDS = ("research_question", "scope", "inclusion_criteria", "exclusion_criteria", "success_criteria", "assumptions", "unknowns", "must_cover")
TEMPLATES = ("research_landscape", "reproduction_review", "method_selection", "experiment_planning")

# Prompt hint only — schemas stay on the wire so prompt-cache prefix stays stable.
# Learning helpers available in every stage (no WRONG_STAGE); they never advance the stage.
_LEARN_TOOLS = (
    "proposal.teach_concept",
    "proposal.give_analogy",
    "proposal.propose_guided_learning",
)

STAGE_TOOLS: dict[str, tuple[str, ...]] = {
    "intake": ("proposal.record_intake", "proposal.ask_frontier", "proposal.record_answers", "proposal.advance", *_LEARN_TOOLS),
    "landscape": (
        "proposal.scan_landscape", "proposal.add_landscape_items", "proposal.label_landscape",
        "proposal.flag_background_gap", "proposal.build_knowledge_map", "proposal.ask_frontier",
        "proposal.record_answers", "proposal.advance", "proposal.go_back", *_LEARN_TOOLS,
    ),
    "converge": (
        "proposal.draft_contract", "proposal.flag_background_gap", "proposal.build_knowledge_map",
        "proposal.advance", "proposal.go_back", *_LEARN_TOOLS,
    ),
    "vet": (
        "proposal.propose_directions", "proposal.critique_direction", "proposal.choose_direction",
        "proposal.scan_landscape", "proposal.draft_contract", "proposal.advance", "proposal.go_back",
        *_LEARN_TOOLS,
    ),
    "contract": ("proposal.draft_contract", "proposal.propose_tasks", "proposal.go_back", *_LEARN_TOOLS),
}


_CODE_HOST = re.compile(r"^https?://(www\.)?(github\.com|gitlab\.com|huggingface\.co/spaces)/", re.I)


def _seed_papers(state: dict[str, Any], limit: int = 8) -> list[str]:
    by_id = {i.get("id"): i for i in state.get("scan") or []}
    order: list[str] = []
    for want in ("interested", None, "confusing"):
        for card in state.get("landscape") or []:
            if card.get("label") == want:
                order += [r for r in card.get("refs") or [] if r not in order]
    order += [i for i in by_id if i not in order]
    urls: list[str] = []
    for ref in order:
        item = by_id.get(ref) or {}
        url = str(item.get("url") or "")
        if item.get("kind") == "paper" and url and not _CODE_HOST.search(url) and url not in urls:
            urls.append(url)
    return urls[:limit]


class ProposalError(Exception):
    def __init__(self, code: str, message: str, resolution: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.resolution = resolution


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _id(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:6]}"


def _empty_state() -> dict[str, Any]:
    return {
        "intake": {"motivation": "", "constraints": [], "seeds": [], "audience": ""},
        "frontier": None,
        "rounds": {s: 0 for s in STAGES},
        "answered": [],
        "scan": [],
        "landscape": [],
        "gaps": [],
        "knowledge_map": {"nodes": [], "edges": []},
        "directions": [],
        "chosen_direction": None,
        "contract": {f: ([] if f != "research_question" else "") for f in CONTRACT_FIELDS} | {"version": 0},
        "contract_versions": [],
        "task_proposals": [],
        "stale": [],
        "guided_offer": None,
    }


class ProposalService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ---- rows -------------------------------------------------------------------------------
    def create(self, conversation_id: str, *, seed: str = "", depth: str = "fast",
               mode: ProposalMode = "guided") -> ProposalProjectTable:
        if depth not in DEPTH:
            raise ProposalError("INVALID_DEPTH", "depth must be fast or deep")
        if mode not in ("guided", "discussion"):
            raise ProposalError("INVALID_MODE", "请选择讨论式或分阶段开题。")
        conv = self.session.get(ConversationTable, conversation_id)
        if conv is None:
            raise ProposalError("NOT_FOUND", "notebook not found")
        conv.kind = "proposal"
        self.session.add(conv)
        seed = seed.strip()[:2000]
        state = _empty_state()
        if mode == "discussion":
            state.update(mode=mode, research=initial_draft(seed))
        row = ProposalProjectTable(
            id=uuid.uuid4().hex, conversation_id=conversation_id, depth=depth, seed=seed, state=state,
        )
        self.session.add(row)
        self._event(row, "created", {"depth": depth, "seed": seed, "mode": mode})
        self.session.refresh(row)
        return row

    def get(self, conversation_id: str) -> ProposalProjectTable | None:
        return self.session.exec(
            select(ProposalProjectTable)
            .where(ProposalProjectTable.conversation_id == conversation_id)
            .order_by(ProposalProjectTable.created_at.desc())
        ).first()

    def require(self, conversation_id: str) -> ProposalProjectTable:
        row = self.get(conversation_id)
        if row is None:
            raise ProposalError("NO_PROPOSAL", "this notebook has no 开题 project", "Create one from the 开题 page")
        return row

    def ensure_editable(self, conversation_id: str) -> None:
        conv = self.session.get(ConversationTable, conversation_id)
        if conv is not None and conv.status == ConversationStatus.ARCHIVED.value:
            raise ProposalError("PROPOSAL_ARCHIVED", "此开题已归档，只能查看。")

    def archive(self, conversation_id: str) -> None:
        self.require(conversation_id)
        try:
            AgentRepository(self.session).archive_conversation(conversation_id)
        except AgentRecordNotFound as exc:
            raise ProposalError("NOT_FOUND", "这条开题已不存在。") from exc
        except ActiveTurnConflict as exc:
            raise ProposalError("PROPOSAL_BUSY", "这条开题仍有进行中的对话，请结束后重试。") from exc

    def source_conversation_id(self, project_id: str) -> str:
        row = self.session.get(ProposalProjectTable, project_id)
        if row is None or self.session.get(ConversationTable, row.conversation_id) is None:
            raise ProposalError("NOT_FOUND", "这条开题已不存在。")
        return row.conversation_id

    def list(self) -> list[ProposalProjectTable]:
        return list(self.session.exec(select(ProposalProjectTable).order_by(ProposalProjectTable.updated_at.desc())).all())

    def _save(self, row: ProposalProjectTable, state: dict[str, Any], kind: str, payload: dict[str, Any]) -> ProposalProjectTable:
        if (row.state.get("experiment_review") and state.get("experiment_design")
                and not payload.get("experiment_design_submitted")
                and any(state["contract"].get(key) != row.state["contract"].get(key) for key in CONTRACT_FIELDS)):
            state["experiment_review"] = self._stale_experiment_review(
                ExperimentReview.model_validate(state["experiment_review"])
            ).model_dump(mode="json")
        # Legacy tools can run while the research draft changes in another session.
        # Update their changed keys against the current JSON instead of rewriting the snapshot.
        separate_keys = {"research", "brief", "mode"}
        pairs: list[Any] = []
        for key, value in state.items():
            if key not in separate_keys and (key not in row.state or value != row.state[key]):
                pairs.extend((f"$.{key}", func.json(json.dumps(value, ensure_ascii=False))))
        removed = [f"$.{key}" for key in row.state.keys() - state.keys() - separate_keys]
        values: dict[str, Any] = {"updated_at": _now()}
        state_update = func.json_set(ProposalProjectTable.state, *pairs) if pairs else ProposalProjectTable.state
        if pairs or removed:
            values["state"] = func.json_remove(state_update, *removed) if removed else state_update
        if state["rounds"] != row.state["rounds"]:
            values["round_count"] = sum(int(v) for v in state["rounds"].values())
        columns = inspect(row).attrs
        for column in ("stage", "depth"):
            if columns[column].history.has_changes():
                values[column] = getattr(row, column)
        with self.session.no_autoflush:
            self.session.exec(update(ProposalProjectTable).where(ProposalProjectTable.id == row.id)
                              .values(**values).execution_options(synchronize_session=False))
        self.session.expire(row)
        self._event(row, kind, payload)
        self.session.refresh(row)
        return row

    def _event(self, row: ProposalProjectTable, kind: str, payload: dict[str, Any], *, event_id: str | None = None) -> None:
        self.session.add(ProposalEventTable(
            id=event_id or uuid.uuid4().hex, project_id=row.id, conversation_id=row.conversation_id,
            stage=row.stage, kind=kind, payload=payload,
        ))
        self.session.commit()

    def log_tool(self, conversation_id: str, tool: str, *, ok: bool, code: str | None = None) -> None:
        row = self.get(conversation_id)
        if row is not None:
            self._event(row, "tool", {"tool": tool, "ok": ok, "code": code})

    def limits(self, row: ProposalProjectTable) -> dict[str, Any]:
        return DEPTH[row.depth]

    # ---- research discussion --------------------------------------------------------------
    def research_draft(self, cid: str | ProposalProjectTable) -> dict[str, Any]:
        if isinstance(cid, ProposalProjectTable):
            return read_draft(cid.state, cid.seed)
        row = self.require(cid)
        self.session.refresh(row)
        return read_draft(row.state, row.seed)

    def patch_research(self, cid: str, body: ResearchPatch, *, actor: ResearchActor = "user",
                       source_id: str | None = None) -> dict[str, Any]:
        return self._edit_research(cid, body, actor=actor, source_id=source_id)

    def undo_research(self, cid: str, body: ResearchUndo) -> dict[str, Any]:
        return self._edit_research(cid, body, actor="user", source_id=None)

    def research_snapshot_for_turn(self, cid: str, frozen: dict, message_id: str) -> dict:
        """Use accepted same-turn edits without folding unrelated concurrent edits into the plan."""
        row = self.require(cid)
        synced = self.session.exec(select(ProposalEventTable).where(
            ProposalEventTable.project_id == row.id, ProposalEventTable.kind == "research_change",
            func.json_extract(ProposalEventTable.payload, "$.source_id") == message_id,
        )).first()
        if synced is None:
            return frozen
        current = self.research_draft(cid)
        revision = synced.payload["version"]
        changed = synced.payload.get("fields", {})
        unchanged = all(field["revision"] == frozen["fields"][key]["revision"]
                        for key, field in current["fields"].items() if key not in changed)
        if current["version"] == revision and unchanged:
            return {"version": revision, "fields": current["fields"]}
        return frozen

    def _edit_research(self, cid: str, body: ResearchPatch | ResearchUndo, *, actor: ResearchActor,
                       source_id: str | None) -> dict[str, Any]:
        row = self.require(cid)
        for _ in range(3):
            self.session.refresh(row)
            self.ensure_editable(cid)
            current = read_draft(row.state, row.seed)
            expected = current["version"]
            if body.base_version > expected:
                raise ProposalError("RESEARCH_VERSION_MISMATCH", "研究摘要版本无效，请刷新后再试。")
            draft = copy.deepcopy(current)
            if isinstance(body, ResearchUndo):
                original = self.session.get(ProposalEventTable, body.change_id)
                if (original is None or original.project_id != row.id or original.kind != "research_change"
                        or original.payload.get("actor") != "assistant" or not original.payload.get("before_fields")):
                    raise ProposalError("RESEARCH_CHANGE_NOT_FOUND", "找不到可撤销的 AI 变更。")
                edit = undo_draft(draft, base_version=body.base_version, change_id=body.change_id, original=original.payload)
                kind = "research_undo"
            else:
                source_text = ""
                if actor == "assistant":
                    source = self.session.get(ConversationMessageTable, source_id) if source_id else None
                    if source is None or source.conversation_id != cid or source.role != "user":
                        raise ProposalError("RESEARCH_SOURCE_REQUIRED", "研究摘要只能引用本开题的用户消息。")
                    prior = self.session.exec(select(ProposalEventTable.id).where(
                        ProposalEventTable.project_id == row.id, ProposalEventTable.kind == "research_change",
                        func.json_extract(ProposalEventTable.payload, "$.source_id") == source.id,
                    ).limit(1)).first()
                    if prior:
                        return current
                    source_text = source.content
                edit = patch_draft(draft, body, actor=actor, source_id=source_id, source_text=source_text)
                kind = "research_change"
            if draft == current and actor == "user":
                return current
            event_id, payload = edit.advance()
            editable = select(ConversationTable.id).where(
                ConversationTable.id == cid, ConversationTable.status != ConversationStatus.ARCHIVED.value,
            ).exists()
            statement = update(ProposalProjectTable).where(
                ProposalProjectTable.id == row.id,
                func.coalesce(func.json_extract(ProposalProjectTable.state, "$.research.version"), 0) == expected,
                editable,
            ).values(
                state=func.json_set(ProposalProjectTable.state, "$.research", func.json(json.dumps(draft, ensure_ascii=False))),
                updated_at=_now(),
            ).execution_options(synchronize_session=False)
            try:
                result = self.session.exec(statement)
                if result.rowcount == 1:
                    self._event(row, kind, payload, event_id=event_id)
                    return draft
            except OperationalError as exc:
                code = getattr(exc.orig, "sqlite_errorcode", 0) or 0
                if code & 0xFF != sqlite3.SQLITE_BUSY:
                    raise
            self.session.rollback()
        raise ProposalError("RESEARCH_CONFLICT", "研究摘要刚有其他修改，请刷新后再试。")

    # ---- views ------------------------------------------------------------------------------
    def view(self, row: ProposalProjectTable) -> dict[str, Any]:
        state = copy.deepcopy(row.state)
        state.pop("experiment_design_repair", None)
        state.pop("brief", None)
        review = self._current_experiment_review(row)
        if review is not None:
            state["experiment_review"] = review.model_dump(mode="json")
        lim = self.limits(row)
        return {
            "id": row.id,
            "conversation_id": row.conversation_id,
            "depth": row.depth,
            "stage": row.stage,
            "status": row.status,
            "seed": row.seed,
            "round_count": row.round_count,
            "limits": {k: (list(v) if isinstance(v, tuple) else v) for k, v in lim.items()},
            "stages": [
                {"id": s, "label": STAGE_ZH[s], "state": self._stage_state(row, s), "rounds": state["rounds"].get(s, 0)}
                for s in STAGES
            ],
            "gate": self.gate(row),
            **state,
            "mode": state.get("mode", "guided"),
            "research": read_draft(state, row.seed),
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }

    def _stage_state(self, row: ProposalProjectTable, stage: str) -> str:
        cur = STAGES.index(row.stage)
        idx = STAGES.index(stage)
        if stage in (row.state.get("stale") or []):
            return "stale"
        return "done" if idx < cur else "active" if idx == cur else "todo"

    def gate(self, row: ProposalProjectTable) -> dict[str, Any]:
        """Whether the current stage may advance, and why not (shown to the user and the model)."""
        s = row.state
        stage = row.stage
        if stage in {"converge", "vet", "contract"} and (problem := self._experiment_problem(row)):
            return {"ok": False, "reason": problem.message, "can_force": False, "can_derive": False}
        if stage == "intake":
            ok = bool((s["intake"].get("motivation") or "").strip())
            return {"ok": ok, "reason": None if ok else "还没记录研究动机"}
        if stage == "landscape":
            # Soft gate: any landscape/scan is enough. Unlabeled families become
            # contract unknowns on advance; mentor may call proposal.label_landscape.
            ok = bool(s["landscape"]) or bool(s["scan"])
            return {"ok": ok, "reason": None if ok else "先扫一圈领域并写入至少一张方法族卡"}
        if stage == "converge":
            ok = bool((s["contract"].get("research_question") or "").strip())
            return {"ok": ok, "reason": None if ok else "研究问题草案还没写进契约"}
        if stage == "vet":
            if not s.get("chosen_direction"):
                return {"ok": False, "reason": "还没选定一个方向"}
            chosen = next((d for d in s.get("directions") or [] if d.get("id") == s["chosen_direction"]), None)
            open_med = [
                c for c in (chosen or {}).get("critiques") or []
                if c.get("resolution") is None and c.get("severity") != "low"
            ]
            if open_med:
                return {
                    "ok": False,
                    "reason": f"还有 {len(open_med)} 条中/高风险质询未处理（接受 / 反驳 / 记为假设）",
                }
            return {"ok": True, "reason": None}
        return {"ok": False, "reason": "已是最后一步：确认契约并派生任务"}

    def compact_state(self, row: ProposalProjectTable) -> str:
        """Short state for the mentor prompt tail (never in the cached prefix)."""
        s = row.state
        if s.get("mode") == "discussion":
            research = read_draft(s, row.seed)
            fields = [
                f"{FIELD_LABELS[key]} ({key}){' [用户固定]' if field['pinned'] else ''}：{field['value'][:250]}"
                for key, field in research["fields"].items() if field["value"] or field["pinned"]
            ]
            return "\n".join([
                f"研究讨论 · 研究摘要版本 v{research['version']}。无需推进五阶段，围绕用户眼下的问题继续。",
                *fields,
                "用户明确表达的字段可用 proposal.sync_research 逐字摘录；推测或备选写为建议。",
                "要设计实验用 proposal.suggest_experiment 草拟，运行结果用 proposal.research_results 读取。",
            ])
        lim = self.limits(row)
        gate = self.gate(row)
        lines = [
            f"开题阶段 {STAGE_ZH[row.stage]}（{row.stage}）；档位 {row.depth}；本阶段已问 {s['rounds'].get(row.stage, 0)}/{lim['stage_rounds']} 轮，全程 {row.round_count}/{lim['total_rounds']} 轮；每轮最多 {lim['per_round']} 题",
            f"推进条件：{'已满足' if gate['ok'] else gate['reason']}",
            "本阶段可调用：" + "、".join(STAGE_TOOLS.get(row.stage, ())) + "（其余 proposal.* 会 WRONG_STAGE；先 advance/go_back）",
        ]
        if row.seed:
            lines.append(f"种子想法：{row.seed[:200]}")
        it = s["intake"]
        if it.get("motivation"):
            lines.append(f"动机：{it['motivation'][:160]}；约束：{'；'.join(it.get('constraints') or [])[:160]}")
        fr = s.get("frontier")
        if fr and fr.get("open"):
            lines.append("待回答问题：" + "；".join(f"{q['id']} {q['question']}" for q in fr["questions"]))
        if s["answered"]:
            lines.append("已答：" + "；".join(f"{a['id']}={a['answer'][:40]}{'(默认)' if a.get('source') == 'default' else ''}" for a in s["answered"][-8:]))
        if s["landscape"]:
            lines.append("全景：" + "；".join(f"{i['id']} {i['title'][:30]}[{i.get('label') or '未标'}]" for i in s["landscape"][:12]))
        if s["scan"]:
            lines.append(f"扫描候选 {len(s['scan'])} 条（引用用 scan id，如 {s['scan'][0]['id']}）")
        if s["gaps"]:
            lines.append("背景缺口：" + "；".join(f"{g['concept']}[{g['status']}]" for g in s["gaps"]))
        offer = s.get("guided_offer")
        if offer and offer.get("status") == "pending":
            lines.append(
                f"引导学习待确认：topic={offer.get('topic','')}（已向用户展示确认卡；勿声称已进入引导学习；用户拒绝则继续开题对话辅导）"
            )
        nodes = s["knowledge_map"]["nodes"]
        if nodes:
            lines.append("知识地图：" + "；".join(f"{n['id']} {n['label']}[{n['status']}]" for n in nodes))
        if s["directions"]:
            lines.append("方向：" + "；".join(f"{d['id']} {d['title'][:30]}（批评 {len(d['critiques'])}）" for d in s["directions"]))
        if s.get("chosen_direction"):
            lines.append(f"已选方向：{s['chosen_direction']}")
        c = s["contract"]
        if c.get("research_question"):
            lines.append(f"契约 v{c.get('version', 0)} 研究问题：{c['research_question'][:160]}")
        review = self._current_experiment_review(row)
        if review is not None:
            lines.append("实验条件检查 " + review.status + "。" + " ".join(issue.message for issue in review.issues[:3]))
        if s["task_proposals"]:
            lines.append("任务提议：" + "；".join(f"{t['id']} {t['title'][:30]}{'(已派生)' if t.get('task_id') else ''}" for t in s["task_proposals"]))
        return "\n".join(lines)

    # ---- tools (validated) ------------------------------------------------------------------
    def _stage_is(self, row: ProposalProjectTable, *allowed: str) -> None:
        if row.stage not in allowed:
            raise ProposalError(
                "WRONG_STAGE",
                f"this action belongs to stage {'/'.join(allowed)}, current stage is {row.stage}",
                "Follow the current stage; use proposal.advance or proposal.go_back to move",
            )

    def _bump_stage_round(self, row: ProposalProjectTable, s: dict[str, Any]) -> None:
        """Count a substantive stage tool (scan/draft/directions/tasks/map) toward depth budget.

        ask_frontier already increments; kickoff-driven tools used to skip this, so fast/deep
        stayed at 1 after a full flow. Bump once per qualifying tool call.
        """
        s["rounds"][row.stage] = int(s["rounds"].get(row.stage, 0)) + 1

    def record_intake(self, cid: str, *, motivation: str, constraints: list[str] | None = None, seeds: list[str] | None = None, audience: str = "") -> dict:
        constraints, seeds = list(constraints or []), list(seeds or [])
        row = self.require(cid)
        self._stage_is(row, "intake")
        if not motivation.strip():
            raise ProposalError("EMPTY_MOTIVATION", "motivation is required")
        s = copy.deepcopy(row.state)
        for url in seeds:
            if not re.match(r"^(https?://|arxiv:|10\.)", url.strip()):
                raise ProposalError("INVALID_SEED", f"seed must be a URL, arXiv id or DOI: {url[:60]}")
        s["intake"] = {"motivation": motivation.strip()[:1000], "constraints": [c.strip()[:200] for c in constraints if c.strip()][:8],
                       "seeds": [u.strip() for u in seeds][:10], "audience": audience.strip()[:200]}
        self._save(row, s, "intake", s["intake"])
        return s["intake"]

    def ask_frontier(self, cid: str, questions: list[dict[str, Any]]) -> dict:
        row = self.require(cid)
        lim = self.limits(row)
        s = copy.deepcopy(row.state)
        if s.get("frontier") and s["frontier"].get("open"):
            raise ProposalError("FRONTIER_OPEN", "the previous questions are not answered yet", "Wait for the user's answers or record them with proposal.record_answers")
        if s["rounds"].get(row.stage, 0) >= lim["stage_rounds"]:
            raise ProposalError("STAGE_ROUND_LIMIT", f"stage {row.stage} already used {lim['stage_rounds']} rounds", "Summarize and call proposal.advance")
        if row.round_count >= lim["total_rounds"]:
            raise ProposalError("TOTAL_ROUND_LIMIT", f"the project already used {lim['total_rounds']} rounds", "Move on with defaults; draft the contract")
        if not questions:
            raise ProposalError("NO_QUESTIONS", "ask at least one question")
        if len(questions) > lim["per_round"]:
            raise ProposalError("TOO_MANY_QUESTIONS", f"at most {lim['per_round']} questions per round in {row.depth} mode")
        out = []
        for q in questions:
            text = str(q.get("question") or "").strip()
            rec = str(q.get("recommended_answer") or "").strip()
            if not text or not rec:
                raise ProposalError("QUESTION_WITHOUT_RECOMMENDATION", "every question needs text and a recommended answer")
            out.append({
                "id": f"{row.stage[0]}{s['rounds'][row.stage] + 1}-{len(out) + 1}",
                "question": text[:300],
                "options": [str(o)[:120] for o in (q.get("options") or [])][:6],
                "recommended_answer": rec[:200],
                "why": str(q.get("why") or "")[:300],
                "kind": q.get("kind") if q.get("kind") in ("choice", "text", "why") else ("choice" if q.get("options") else "text"),
            })
        s["rounds"][row.stage] = s["rounds"].get(row.stage, 0) + 1
        s["frontier"] = {"stage": row.stage, "round": s["rounds"][row.stage], "questions": out, "open": True}
        self._save(row, s, "ask_frontier", {"count": len(out)})
        return s["frontier"]

    def record_answers(self, cid: str, answers: list[dict[str, Any]]) -> dict:
        row = self.require(cid)
        s = copy.deepcopy(row.state)
        fr = s.get("frontier")
        if not fr or not fr.get("open"):
            raise ProposalError("NO_OPEN_QUESTIONS", "there are no open questions to answer")
        by_id = {q["id"]: q for q in fr["questions"]}
        given = {}
        for a in answers:
            qid = str(a.get("id") or a.get("question_id") or "")
            if qid not in by_id:
                raise ProposalError("UNKNOWN_QUESTION", f"unknown question id {qid}", "Use the ids from the open frontier")
            given[qid] = a
        for qid, q in by_id.items():
            a = given.get(qid)
            text = str((a or {}).get("answer") or "").strip()
            source = (a or {}).get("source") or "user"
            if not text or text in {"不知道", "不确定", "你定", "帮我定"}:
                text, source = q["recommended_answer"], "default"
            s["answered"].append({"id": qid, "stage": fr["stage"], "question": q["question"], "answer": text[:600], "source": source})
            if source == "default":
                s["contract"]["assumptions"] = list(dict.fromkeys([*s["contract"]["assumptions"], f"{q['question'][:60]} → {text[:80]}（默认，用户未确认）"]))
        fr["open"] = False
        s["frontier"] = fr
        if fr["stage"] == "intake" and not s["intake"].get("motivation"):
            first = next((a for a in s["answered"] if a["stage"] == "intake" and a["source"] == "user"), None)
            if first:
                s["intake"]["motivation"] = first["answer"][:1000]
        self._save(row, s, "answers", {"count": len(by_id), "defaults": sum(1 for a in s["answered"][-len(by_id):] if a["source"] == "default")})
        return {"answered": s["answered"][-len(by_id):]}

    def record_scan(self, cid: str, items: list[dict[str, Any]]) -> list[dict]:
        row = self.require(cid)
        self._stage_is(row, "landscape", "vet")
        s = copy.deepcopy(row.state)
        start = len(s["scan"])
        new = []
        for i, it in enumerate(items):
            rel = it.get("reliability")
            if rel not in ("reliable", "unreliable", "unknown"):
                rel = "unknown"
            summary = str(it.get("summary") or "")[:400]
            if rel == "unreliable" and summary and "链接存疑" not in summary:
                summary = f"〔链接存疑〕{summary}"[:400]
            elif rel == "unreliable" and not summary:
                summary = "〔链接存疑〕未通过可达性检查"
            new.append({
                "id": f"P{start + i + 1}", "kind": it.get("kind", "paper"),
                "title": str(it.get("title") or "")[:240],
                "url": it.get("url"), "year": it.get("year"), "summary": summary,
                "reliability": rel,
            })
        s["scan"].extend(new)
        if new:
            self._bump_stage_round(row, s)
        self._save(row, s, "scan", {"count": len(new)})
        return new

    def _known_refs(self, s: dict[str, Any]) -> set[str]:
        return {x["id"] for x in s["scan"]} | {x["id"] for x in s["landscape"]}

    def add_landscape_items(self, cid: str, items: list[dict[str, Any]]) -> list[dict]:
        row = self.require(cid)
        self._stage_is(row, "landscape")
        s = copy.deepcopy(row.state)
        refs = {x["id"]: x for x in s["scan"]}
        added = []
        for it in items:
            rep = [r for r in (it.get("refs") or []) if r]
            bad = [r for r in rep if r not in refs]
            if bad:
                raise ProposalError("UNKNOWN_REF", f"refs not in the scan: {', '.join(bad)}", "Cite only P# ids returned by proposal.scan_landscape")
            if not str(it.get("title") or "").strip():
                raise ProposalError("EMPTY_TITLE", "landscape item needs a title")
            entry = {"id": f"L{len(s['landscape']) + 1}", "family": str(it.get("family") or "其他")[:60], "title": str(it["title"])[:120],
                     "summary": str(it.get("summary") or "")[:400], "refs": rep[:3],
                     "representative": [refs[r]["title"] for r in rep[:3]], "label": None}
            s["landscape"].append(entry)
            added.append(entry)
        self._save(row, s, "landscape", {"count": len(added)})
        return added

    def label_landscape(self, cid: str, item_id: str, label: str | None) -> dict:
        row = self.require(cid)
        self._stage_is(row, "landscape", "converge")
        if label is not None and label not in LANDSCAPE_LABELS:
            raise ProposalError("INVALID_LABEL", "label must be interested, irrelevant or confusing")
        s = copy.deepcopy(row.state)
        item = next((i for i in s["landscape"] if i["id"] == item_id), None)
        if item is None:
            raise ProposalError("UNKNOWN_ITEM", f"unknown landscape item {item_id}")
        item["label"] = label
        if label == "confusing" and not any(g["concept"] == item["title"] for g in s["gaps"]):
            s["gaps"].append({"id": _id("g"), "concept": item["title"], "reason": "全景阶段标为看不懂", "status": "open", "origin": item_id})
        self._save(row, s, "label", {"item": item_id, "label": label})
        return item

    def flag_background_gap(self, cid: str, concept: str, reason: str) -> dict:
        row = self.require(cid)
        s = copy.deepcopy(row.state)
        concept = concept.strip()[:80]
        if not concept:
            raise ProposalError("EMPTY_CONCEPT", "concept is required")
        existing = next((g for g in s["gaps"] if g["concept"] == concept), None)
        if existing:
            return existing
        gap = {"id": _id("g"), "concept": concept, "reason": reason.strip()[:200], "status": "open", "origin": "mentor"}
        s["gaps"].append(gap)
        self._save(row, s, "gap", gap)
        return gap

    def _resolve_topic(self, s: dict[str, Any], *, topic: str = "", node_id: str | None = None, gap_id: str | None = None) -> dict[str, Any]:
        """Pick a concept from KM / gap / free text for teach / analogy / guided offer."""
        nodes = (s.get("knowledge_map") or {}).get("nodes") or []
        gaps = s.get("gaps") or []
        node = next((n for n in nodes if n.get("id") == node_id), None) if node_id else None
        gap = next((g for g in gaps if g.get("id") == gap_id), None) if gap_id else None
        label = (topic or "").strip()
        if node:
            label = label or str(node.get("label") or "")
        elif gap:
            label = label or str(gap.get("concept") or "")
        label = label.strip()[:80]
        if not label:
            raise ProposalError("EMPTY_TOPIC", "topic, node_id or gap_id is required", "Pass a concept name or a knowledge-map / gap id")
        return {"topic": label, "node": node, "gap": gap}

    def teach_concept(self, cid: str, *, topic: str = "", node_id: str | None = None, gap_id: str | None = None) -> dict[str, Any]:
        """Return a teaching scaffold for one concept. Model writes the reply; never grades."""
        row = self.require(cid)
        s = row.state
        resolved = self._resolve_topic(s, topic=topic, node_id=node_id, gap_id=gap_id)
        node, gap = resolved["node"], resolved["gap"]
        prereqs: list[str] = []
        summary = ""
        status = "open"
        if node:
            id_to_label = {n["id"]: n["label"] for n in (s.get("knowledge_map") or {}).get("nodes") or []}
            prereqs = [id_to_label.get(p, p) for p in (node.get("prereqs") or [])]
            summary = str(node.get("summary") or "")
            status = str(node.get("status") or "untested")
        elif gap:
            summary = str(gap.get("reason") or "")
            status = str(gap.get("status") or "open")
        brief = {
            "topic": resolved["topic"],
            "summary": summary[:300],
            "prereqs": prereqs[:5],
            "status": status,
            "outline": [
                "用一句话讲清它是什么、解决什么问题",
                "补 1 个日常或研究里的小例子",
                "点明和当前开题方向的关系（若有）",
            ],
            "reply_shape": "中文：1–2 句结论 + 至多 3 条要点 + 1 个小例子。不要出题、不要评分。",
        }
        return brief

    def give_analogy(self, cid: str, *, topic: str = "", node_id: str | None = None, gap_id: str | None = None, domain: str = "") -> dict[str, Any]:
        """Return an analogy brief so the mentor can explain with one concrete metaphor."""
        row = self.require(cid)
        resolved = self._resolve_topic(row.state, topic=topic, node_id=node_id, gap_id=gap_id)
        domain = (domain or "").strip()[:40]
        brief = {
            "topic": resolved["topic"],
            "domain": domain or "日常生活或常见工程",
            "reply_shape": (
                f"用「{domain or '日常生活'}」里的一个类比讲清「{resolved['topic']}」："
                "先说类比，再对照回概念本身一句。中文，不超过 5 句。不要出题。"
            ),
        }
        return brief

    def propose_guided_learning(
        self,
        cid: str,
        *,
        topic: str,
        reason: str = "",
        node_id: str | None = None,
        gap_id: str | None = None,
    ) -> dict[str, Any]:
        """Propose entering 引导学习. Does NOT navigate — user must approve the soft-gate card."""
        row = self.require(cid)
        s = copy.deepcopy(row.state)
        resolved = self._resolve_topic(s, topic=topic, node_id=node_id, gap_id=gap_id)
        offer = {
            "status": "pending",
            "topic": resolved["topic"],
            "reason": (reason or "").strip()[:200],
            "node_id": node_id,
            "gap_id": gap_id,
            "prompt_zh": f"检测到基础缺口「{resolved['topic']}」，是否进入引导学习？",
        }
        s["guided_offer"] = offer
        self._save(row, s, "guided_offer", {"status": "pending", "topic": offer["topic"]})
        return {
            **offer,
            "note": (
                "A confirm card is shown to the user. Do NOT claim guided learning started. "
                "If they decline, stay in 开题 chat and keep tutoring with teach_concept / give_analogy."
            ),
        }

    def resolve_guided_offer(self, cid: str, decision: str) -> dict[str, Any]:
        """User accepts or declines the pending guided-learning offer (never called by the model)."""
        if decision not in ("accept", "decline"):
            raise ProposalError("INVALID_DECISION", "decision must be accept or decline")
        row = self.require(cid)
        s = copy.deepcopy(row.state)
        offer = s.get("guided_offer")
        if not offer or offer.get("status") != "pending":
            raise ProposalError("NO_OFFER", "没有待确认的引导学习邀请", "先由导师调用 proposal.propose_guided_learning")
        topic = str(offer.get("topic") or "")
        if decision == "decline":
            s["guided_offer"] = {**offer, "status": "declined"}
            self._save(row, s, "guided_offer", {"status": "declined", "topic": topic})
            return {"status": "declined", "topic": topic, "guided": False}
        s["guided_offer"] = {**offer, "status": "accepted"}
        self._save(row, s, "guided_offer", {"status": "accepted", "topic": topic})
        # Flip notebook into 引导学习 UI; StartScreen prefills goal from topic.
        from .notebook_service import NotebookService

        ns = NotebookService(self.session)
        current, rev, exists = ns._load_settings(cid)
        merged = current.model_copy(update={"guided": True, "goal": (topic or current.goal)[:400]})
        ns._save_settings(cid, current, merged, rev, exists)
        return {"status": "accepted", "topic": topic, "guided": True}


    def build_knowledge_map(self, cid: str, nodes: list[dict[str, Any]]) -> dict:
        """Build a multi-parent DAG knowledge map (prereq / related / parallel edges + optional clusters)."""
        row = self.require(cid)
        if not 3 <= len(nodes) <= 8:
            raise ProposalError("MAP_SIZE", "the knowledge map needs 3-8 nodes")
        s = copy.deepcopy(row.state)
        ids = [str(n.get("id") or "").strip() for n in nodes]
        if len(set(ids)) != len(ids) or not all(ids):
            raise ProposalError("MAP_IDS", "node ids must be unique and non-empty")
        out = []
        for n in nodes:
            pre = [p for p in (n.get("prereqs") or [])]
            related = [p for p in (n.get("related") or [])]
            parallel = [p for p in (n.get("parallel") or [])]
            for kind, refs in (("prereq", pre), ("related", related), ("parallel", parallel)):
                bad = [p for p in refs if p not in ids or p == n.get("id")]
                if bad:
                    raise ProposalError("MAP_EDGE", f"unknown {kind} neighbor {bad[0]}")
            cluster = str(n.get("cluster") or "").strip()[:40] or None
            q = n.get("question") or {}
            options = [str(o)[:160] for o in (q.get("options") or [])]
            ans = q.get("answer_index")
            if not str(q.get("stem") or "").strip() or len(options) < 2 or not isinstance(ans, int) or not 0 <= ans < len(options):
                raise ProposalError("MAP_QUESTION", f"node {n['id']} needs a stem, ≥2 options and a valid answer_index")
            out.append({
                "id": n["id"], "label": str(n.get("label") or n["id"])[:60], "summary": str(n.get("summary") or "")[:300],
                "prereqs": pre, "related": related, "parallel": parallel, "cluster": cluster,
                "status": "untested", "attempts": 0, "last_answer": None,
                "question": {"stem": str(q["stem"])[:400], "options": options[:5], "answer_index": ans,
                             "explain": str(q.get("explain") or "")[:500]},
            })
        graph = {n["id"]: set(n["prereqs"]) for n in out}
        seen: set[str] = set()
        while graph:
            free = [k for k, v in graph.items() if not (v - seen)]
            if not free:
                raise ProposalError("MAP_CYCLE", "prerequisite edges must not form a cycle")
            for k in free:
                seen.add(k)
                graph.pop(k)
        edges: list[dict[str, str]] = []
        for n in out:
            for p in n["prereqs"]:
                edges.append({"id": f"e-{p}-{n['id']}-prereq", "source": p, "target": n["id"], "kind": "prereq"})
            for p in n["related"]:
                a, b = sorted([p, n["id"]])
                eid = f"e-{a}-{b}-related"
                if not any(e["id"] == eid for e in edges):
                    edges.append({"id": eid, "source": a, "target": b, "kind": "related"})
            for p in n["parallel"]:
                a, b = sorted([p, n["id"]])
                eid = f"e-{a}-{b}-parallel"
                if not any(e["id"] == eid for e in edges):
                    edges.append({"id": eid, "source": a, "target": b, "kind": "parallel"})
        s["knowledge_map"] = {"nodes": out, "edges": edges}
        for n in out:
            if not any(g["concept"] == n["label"] for g in s["gaps"]):
                s["gaps"].append({"id": _id("g"), "concept": n["label"], "reason": "知识地图节点（待检查）", "status": "open", "origin": n["id"]})
        self._bump_stage_round(row, s)
        self._save(row, s, "knowledge_map", {"count": len(out), "edges": len(edges)})
        return s["knowledge_map"]

    def answer_checkpoint(self, cid: str, node_id: str, choice: int | None) -> dict:
        """Deterministic grading; a wrong or 不知道 answer becomes a background gap and an assumption."""
        from .notebook_mastery import MasteryService

        row = self.require(cid)
        s = copy.deepcopy(row.state)
        node = next((n for n in s["knowledge_map"]["nodes"] if n["id"] == node_id), None)
        if node is None:
            raise ProposalError("UNKNOWN_NODE", f"unknown knowledge-map node {node_id}")
        q = node["question"]
        if choice is not None and not 0 <= choice < len(q["options"]):
            raise ProposalError("INVALID_CHOICE", "choice is out of range")
        correct = choice == q["answer_index"]
        node["attempts"] += 1
        node["last_answer"] = choice
        node["status"] = "mastered" if correct else "gap"
        gap = next((g for g in s["gaps"] if g["concept"] == node["label"]), None)
        if gap is None:
            gap = {"id": _id("g"), "concept": node["label"], "reason": "检查题", "status": "open", "origin": node_id}
            s["gaps"].append(gap)
        gap["status"] = "mastered" if correct else "gap"
        note = f"背景缺口：{node['label']}（检查题未通过，结论里涉及它的部分需补背景）"
        assumptions = [a for a in s["contract"]["assumptions"] if a != note]
        if not correct:
            assumptions.append(note)
        s["contract"]["assumptions"] = assumptions
        MasteryService(self.session).record(
            cid, term=node["label"], status="mastered" if correct else "review", source="proposal",
            misconception=None if correct or choice is None else f"选了「{q['options'][choice]}」",
        )
        self._save(row, s, "checkpoint", {"node": node_id, "correct": correct})
        return {
            "node_id": node_id, "correct": correct, "status": node["status"],
            "answer_index": q["answer_index"], "explain": q["explain"],
            "your_answer": None if choice is None else q["options"][choice],
            "correct_answer": q["options"][q["answer_index"]],
        }

    def propose_directions(self, cid: str, directions: list[dict[str, Any]]) -> list[dict]:
        row = self.require(cid)
        self._stage_is(row, "vet")
        lo, hi = self.limits(row)["directions"]
        if not lo <= len(directions) <= hi + 1:
            raise ProposalError("DIRECTION_COUNT", f"propose {lo}-{hi} directions in {row.depth} mode")
        s = copy.deepcopy(row.state)
        s["directions"] = [{"id": f"D{i + 1}", "title": str(d.get("title") or "")[:120], "summary": str(d.get("summary") or "")[:500],
                            "research_question": str(d.get("research_question") or "")[:300], "critiques": [], "recommended": bool(d.get("recommended"))}
                           for i, d in enumerate(directions)]
        if any(not d["title"] for d in s["directions"]):
            raise ProposalError("EMPTY_TITLE", "every direction needs a title")
        s["chosen_direction"] = None
        if not row.state.get("directions"):
            self._bump_stage_round(row, s)
        self._save(row, s, "directions", {"count": len(directions)})
        return s["directions"]

    def critique_direction(self, cid: str, direction_id: str, *, kind: str, text: str, severity: str = "medium", evidence: list[str] | None = None) -> dict:
        evidence = list(evidence or [])
        row = self.require(cid)
        self._stage_is(row, "vet")
        s = copy.deepcopy(row.state)
        d = next((x for x in s["directions"] if x["id"] == direction_id), None)
        if d is None:
            raise ProposalError("UNKNOWN_DIRECTION", f"unknown direction {direction_id}")
        if kind not in CRITIQUE_KINDS:
            raise ProposalError("INVALID_KIND", f"kind must be one of {', '.join(CRITIQUE_KINDS)}")
        if severity not in ("low", "medium", "high"):
            raise ProposalError("INVALID_SEVERITY", "severity must be low, medium or high")
        refs = self._known_refs(s)
        if kind in ("novelty", "contrarian") and not evidence:
            raise ProposalError("CRITIQUE_WITHOUT_EVIDENCE", "novelty and contrarian critiques must cite scan/landscape ids", "Run proposal.scan_landscape first and cite P#/L# ids")
        bad = [e for e in evidence if e not in refs]
        if bad:
            raise ProposalError("UNKNOWN_REF", f"evidence not found: {', '.join(bad)}")
        c = {"id": f"{direction_id}-c{len(d['critiques']) + 1}", "kind": kind, "severity": severity, "text": text.strip()[:500], "evidence": evidence[:4], "resolution": None}
        d["critiques"].append(c)
        self._save(row, s, "critique", {"direction": direction_id, "kind": kind})
        return c

    def resolve_critique(self, cid: str, critique_id: str, resolution: str) -> dict:
        row = self.require(cid)
        if resolution not in ("accepted", "rebutted", "assumption"):
            raise ProposalError("INVALID_RESOLUTION", "resolution must be accepted, rebutted or assumption")
        s = copy.deepcopy(row.state)
        for d in s["directions"]:
            for c in d["critiques"]:
                if c["id"] == critique_id:
                    c["resolution"] = resolution
                    if resolution == "assumption":
                        s["contract"]["assumptions"] = list(dict.fromkeys([*s["contract"]["assumptions"], f"{d['title'][:40]}：{c['text'][:100]}（质询未解决，记为假设）"]))
                    self._save(row, s, "resolve", {"critique": critique_id, "resolution": resolution})
                    return c
        raise ProposalError("UNKNOWN_CRITIQUE", f"unknown critique {critique_id}")

    def choose_direction(self, cid: str, direction_id: str) -> dict:
        row = self.require(cid)
        self._stage_is(row, "vet")
        s = copy.deepcopy(row.state)
        d = next((x for x in s["directions"] if x["id"] == direction_id), None)
        if d is None:
            raise ProposalError("UNKNOWN_DIRECTION", f"unknown direction {direction_id}")
        s["chosen_direction"] = direction_id
        if d.get("research_question"):
            s["contract"]["research_question"] = d["research_question"]
        # Medium+ critiques must be resolved before gate.ok; force-advance records them as unknowns.
        self._save(row, s, "choose", {"direction": direction_id})
        return d

    def _review_experiment(self, cid: str, design: ExperimentDesign | None) -> ExperimentReview:
        from .notebook_service import NotebookService

        sources = {}
        scopes = {}
        if design is not None:
            supplied = sorted({ref for refs in design.evidence_refs.values() for ref in refs})
            normalized = {ref: ref[1:-1] if ref.startswith("[") and ref.endswith("]") else ref for ref in supplied}
            resolved = NotebookService(self.session).citation_snapshot(cid, list(normalized.values()), enabled_only=True)
            for ref, label in normalized.items():
                citation = resolved.get(label)
                if citation is None:
                    continue
                source = self.session.get(NotebookSourceTable, citation["source_id"])
                chunk = self.session.get(NotebookSourceChunkTable, citation["chunk_id"])
                if source is None or chunk is None:
                    continue
                identity = DesignSource(chunk.id, source.updated_at.isoformat(),
                                        hashlib.sha256(chunk.text.encode("utf-8")).hexdigest(),
                                        structured_source_conditions(chunk.text))
                sources[ref] = identity
                # Only file provenance resolves a dataset scope. The display title can be edited.
                path = (chunk.meta or {}).get("path")
                if source.kind == "file" and source.mime_type == "text/csv":
                    scope_id = source.id
                elif isinstance(path, str) and path.lower().endswith((".csv", ".tsv", ".parquet", ".npy", ".npz", ".jsonl")):
                    scope_id = f"{source.id}:{path}"
                else:
                    continue
                identity = DesignSource(scope_id, source.updated_at.isoformat(), source.id)
                for alias in (scope_id, ref, label, f"[{label}]"):
                    scopes[alias] = identity
        return review_experiment_design(design, sources, scopes=scopes)

    @staticmethod
    def _stale_experiment_review(review: ExperimentReview) -> ExperimentReview:
        if any(issue.code == "DESIGN_REVIEW_STALE" for issue in review.issues):
            return review
        issue = DesignIssue(code="DESIGN_REVIEW_STALE", field="experiment_design", severity="question",
                            message="契约条件或引用来源已变化，请重新核对实验设计。")
        return review.model_copy(update={"status": "blocked" if review.status == "blocked" else "needs_information",
                                         "issues": [issue, *(i for i in review.issues if i.severity == "block")],
                                         "checked_fields": [], "unconfirmed_fields": ["experiment_design"]})

    def _current_experiment_review(self, row: ProposalProjectTable) -> ExperimentReview | None:
        stored = row.state.get("experiment_review")
        if stored is None:
            return None
        review = ExperimentReview.model_validate(stored)
        candidate = row.state.get("experiment_design")
        if candidate is not None:
            current = self._review_experiment(row.conversation_id, ExperimentDesign.model_validate(candidate))
            if current.source_binding != review.source_binding or current.design_hash != review.design_hash:
                return self._stale_experiment_review(review)
        return review

    def _experiment_problem(self, row: ProposalProjectTable) -> ProposalError | None:
        review = self._current_experiment_review(row)
        if review is None:
            return None
        if review.status == "blocked":
            return ProposalError("EXPERIMENT_DESIGN_BLOCKED", "实验设计有冲突，请修订方案后继续。")
        raw_design = row.state.get("experiment_design")
        design = ExperimentDesign.model_validate(raw_design) if raw_design is not None else None
        if design_needs_confirmation(design, review):
            return ProposalError("EXPERIMENT_DESIGN_NEEDS_INFORMATION", "请先核对影响实验方案的条件。")
        return None

    def experiment_publication_issue(self, cid: str, submitted_design: dict[str, Any] | None) -> str | None:
        """Return user guidance if this turn's submitted draft cannot be published as a plan."""
        pending = "这次实验草稿的条件还未核对。请确认实验目标和影响验证的条件，再更新草稿。"
        if submitted_design is None:
            return pending
        try:
            design = ExperimentDesign.model_validate(submitted_design)
        except ValidationError:
            return pending
        row = self.get(cid)
        if row is None:
            return pending
        review = self._current_experiment_review(row)
        if review is None or review.design_hash != design_fingerprint(design):
            return pending
        stale = next((issue for issue in review.issues if issue.code == "DESIGN_REVIEW_STALE"), None)
        if stale is not None:
            return stale.message
        if review.status != "blocked" and not design_needs_confirmation(design, review):
            return None
        issues = sorted((issue for issue in review.issues if issue.severity != "note"),
                        key=lambda issue: issue.severity != "block")[:3]
        if not issues:
            return pending
        next_step = {
            "SAMPLE_CAPACITY_EXCEEDED": "请确认要比较哪些符合上限的底库规模。",
            "TRUTH_SCOPE_MISMATCH": "请确认要衡量同库准确性还是覆盖损失。",
        }.get(issues[0].code, "")
        capacity = declared_base_capacity(design)
        capacity_note = ""
        if capacity is not None and capacity >= 0 and not any(
            issue.code == "SAMPLE_CAPACITY_EXCEEDED" for issue in review.issues
        ):
            capacity_note = f"若草稿中的划分成立，底库最多 {design.total_samples} − {design.held_out_samples} = {capacity} 条。"
        sections = ["实验草稿还需要修订或确认。", capacity_note,
                    "\n".join(f"- {issue.message}" for issue in issues), next_step]
        return "\n\n".join(section for section in sections if section)

    def draft_contract(self, cid: str, fields: dict[str, Any], *, by_user: bool = False,
                       experiment_design: ExperimentDesign | None = None, experiment_design_required: bool = False,
                       repair: dict[str, Any] | None = None) -> dict:
        row = self.require(cid)
        if not by_user:
            self._stage_is(row, "converge", "vet", "contract")
        s = copy.deepcopy(row.state)
        unknown = [k for k in fields if k not in CONTRACT_FIELDS]
        if unknown:
            raise ProposalError("UNKNOWN_FIELD", f"unknown contract fields: {', '.join(unknown)}")
        c = s["contract"]
        rq_was_empty = not str(c.get("research_question") or "").strip()
        for k, v in fields.items():
            if k == "research_question":
                c[k] = str(v or "").strip()[:400]
            else:
                items = v if isinstance(v, list) else [v]
                c[k] = [str(x).strip()[:300] for x in items if str(x).strip()][:12]
        s["contract"] = c
        submitted = experiment_design is not None
        if submitted or (experiment_design_required and not s.get("experiment_design")):
            if experiment_design is not None:
                s["experiment_design"] = experiment_design.model_dump(mode="json")
                s.pop("experiment_design_repair", None)
            s["experiment_review"] = self._review_experiment(cid, experiment_design).model_dump(mode="json")
        if repair is not None:
            s["experiment_design_repair"] = repair
            if s.get("experiment_design") and s.get("experiment_review"):
                s["experiment_review"] = self._stale_experiment_review(
                    ExperimentReview.model_validate(s["experiment_review"])
                ).model_dump(mode="json")
        if rq_was_empty and str(c.get("research_question") or "").strip():
            self._bump_stage_round(row, s)
        self._save(row, s, "contract_draft", {"fields": sorted(fields), "experiment_design_submitted": submitted})
        return c

    def propose_tasks(self, cid: str, tasks: list[dict[str, Any]]) -> list[dict]:
        row = self.require(cid)
        self._stage_is(row, "contract")
        if not 1 <= len(tasks) <= 4:
            raise ProposalError("TASK_COUNT", "propose 1-4 tasks")
        s = copy.deepcopy(row.state)
        if not s["contract"].get("research_question"):
            raise ProposalError("NO_CONTRACT", "draft the contract's research question first")
        out = []
        for i, t in enumerate(tasks):
            mode = t.get("research_mode") or ("repo" if t.get("repo_urls") else "paper_only")
            if mode not in ("repo", "paper_only"):
                raise ProposalError("INVALID_MODE", "research_mode must be repo or paper_only")
            template = t.get("template") or ("research_landscape" if mode == "paper_only" else "method_selection")
            if template not in TEMPLATES:
                raise ProposalError("INVALID_TEMPLATE", f"template must be one of {', '.join(TEMPLATES)}")
            repos = [u for u in (t.get("repo_urls") or []) if u][:5]
            if mode == "paper_only" and repos:
                raise ProposalError("MODE_CONFLICT", "a paper_only task cannot carry repo_urls")
            # Code-host links are not papers: a paper_only task listing GitHub repos as
            # paper_urls would make the paper pipeline fetch READMEs (role-play run 4).
            papers = [u for u in (t.get("paper_urls") or []) if u and not _CODE_HOST.search(str(u))][:10]
            goal = str(t.get("goal") or "").strip()
            if not goal:
                raise ProposalError("EMPTY_GOAL", "every task needs a goal")
            out.append({"id": f"T{i + 1}", "title": str(t.get("title") or goal)[:80], "goal": goal[:1000], "template": template,
                        "research_mode": mode, "repo_urls": repos, "paper_urls": papers, "task_id": None})
        first = not row.state.get("task_proposals")
        s["task_proposals"] = out
        if any(t["template"] == "experiment_planning" for t in out) and not s.get("experiment_review"):
            s["experiment_review"] = self._review_experiment(cid, None).model_dump(mode="json")
        if first and out:
            self._bump_stage_round(row, s)
        self._save(row, s, "task_proposals", {"count": len(out)})
        return out

    def advance(self, cid: str, *, force: bool = False) -> dict:
        row = self.require(cid)
        gate = self.gate(row)
        idx = STAGES.index(row.stage)
        if idx == len(STAGES) - 1:
            raise ProposalError("LAST_STAGE", "already at the contract stage")
        if row.stage in {"converge", "vet"} and (problem := self._experiment_problem(row)):
            raise problem
        if not gate["ok"] and not force:
            raise ProposalError("GATE_NOT_MET", gate["reason"] or "gate not met", "Help the user meet the gate; never advance on your own judgment")
        s = copy.deepcopy(row.state)
        if s.get("frontier") and s["frontier"].get("open"):
            s["frontier"]["open"] = False
        if row.stage == "landscape":
            unlabeled = [i for i in s["landscape"] if not i.get("label")]
            interested = [i for i in s["landscape"] if i.get("label") == "interested"]
            if unlabeled and not interested:
                note = "全景未标注兴趣，暂把「" + "、".join(i["title"][:24] for i in unlabeled[:4]) + "」记为待确认关注点"
                s["contract"]["unknowns"] = list(dict.fromkeys([*s["contract"].get("unknowns", []), note]))
            elif unlabeled:
                note = "全景未标注：" + "、".join(i["title"][:24] for i in unlabeled[:4])
                s["contract"]["assumptions"] = list(dict.fromkeys([*s["contract"].get("assumptions", []), note + "（推进时未标，默认非主线）"]))
        if row.stage == "vet" and force:
            chosen = next((d for d in s.get("directions") or [] if d.get("id") == s.get("chosen_direction")), None)
            for c in (chosen or {}).get("critiques") or []:
                if c.get("resolution") is None and c.get("severity") != "low":
                    note = f"{c['text'][:100]}（强制推进时未处理的{c['kind']}质询）"
                    s["contract"]["unknowns"] = list(dict.fromkeys([*s["contract"].get("unknowns", []), note]))
        s["stale"] = [x for x in s.get("stale", []) if x != row.stage]
        row.stage = STAGES[idx + 1]
        self._save(row, s, "advance", {"to": row.stage, "forced": force})
        return {"stage": row.stage}

    def go_back(self, cid: str, stage: str) -> dict:
        row = self.require(cid)
        if stage not in STAGES or STAGES.index(stage) >= STAGES.index(row.stage):
            raise ProposalError("INVALID_BACK", "go_back only moves to an earlier stage")
        s = copy.deepcopy(row.state)
        # Later stages may now be out of date: mark them, keep their content.
        s["stale"] = list(dict.fromkeys([*s.get("stale", []), *STAGES[STAGES.index(stage) + 1: STAGES.index(row.stage) + 1]]))
        if s.get("frontier") and s["frontier"].get("open"):
            s["frontier"]["open"] = False
        row.stage = stage
        self._save(row, s, "back", {"to": stage})
        return {"stage": stage, "stale": s["stale"]}

    def upgrade_depth(self, cid: str, depth: str) -> dict:
        row = self.require(cid)
        if depth not in DEPTH:
            raise ProposalError("INVALID_DEPTH", "depth must be fast or deep")
        if row.depth == "deep" and depth == "fast":
            raise ProposalError("DEPTH_DOWNGRADE", "depth can only be upgraded (fast → deep)")
        row.depth = depth
        self._save(row, row.state, "depth", {"depth": depth})
        return {"depth": depth}

    # ---- contract → tasks -------------------------------------------------------------------
    def contract_snapshot(self, row: ProposalProjectTable) -> dict[str, Any]:
        c = dict(row.state["contract"])
        c["direction"] = next((d["title"] for d in row.state["directions"] if d["id"] == row.state.get("chosen_direction")), None)
        c["background_gaps"] = [g["concept"] for g in row.state["gaps"] if g["status"] == "gap"]
        if "experiment_design" in row.state:
            c["experiment_design"] = copy.deepcopy(row.state["experiment_design"])
        review = self._current_experiment_review(row)
        if review is not None:
            c["experiment_review"] = review.model_dump(mode="json")
        return c

    def check_derivation(self, cid: str) -> ProposalProjectTable:
        row = self.require(cid)
        self._stage_is(row, "contract")
        if problem := self._experiment_problem(row):
            raise problem
        return row

    def derive_tasks(self, cid: str, proposal_ids: list[str], *, task_service, discovered: dict[str, list[str]] | None = None) -> list[dict]:
        """User action (not a model tool): freeze contract vN and create one task per proposal."""
        from ..models.task import TaskCreateRequest

        row = self.check_derivation(cid)
        s = copy.deepcopy(row.state)
        chosen = [t for t in s["task_proposals"] if t["id"] in proposal_ids]
        if not chosen:
            raise ProposalError("NO_TASKS", "pick at least one task proposal")
        version = int(s["contract"].get("version") or 0) + 1
        s["contract"]["version"] = version
        snapshot = self.contract_snapshot(row) | {"version": version}
        s["contract_versions"].append({"version": version, "contract": snapshot, "at": _now().isoformat()})
        created = []
        for t in chosen:
            if t.get("task_id"):
                continue
            papers = [u for u in t["paper_urls"] if not _CODE_HOST.search(str(u))]
            if t["research_mode"] == "paper_only" and not papers:
                # A paper_only task with no seeds produced an empty report (real run): seed it
                # with the scanned papers the user marked interesting, then other landscape refs.
                papers = _seed_papers(s) or [u for u in (discovered or {}).get(t["id"], []) if not _CODE_HOST.search(u)][:8]
                t["paper_urls"] = papers
            req = TaskCreateRequest(
                goal=t["goal"], repo_urls=t["repo_urls"], paper_urls=papers, template=t["template"],
                research_mode=t["research_mode"], proposal_id=row.id, contract_version=version,
                research_contract={k: snapshot[k] for k in (*CONTRACT_FIELDS, "direction", "experiment_design",
                                                            "experiment_review") if k in snapshot},
            )
            task = task_service.create_task(req)
            task_id = getattr(task, "task_id", None) or task["task_id"]
            t["task_id"] = task_id
            created.append({"proposal_id": t["id"], "task_id": task_id, "research_mode": t["research_mode"]})
        self._save(row, s, "derive", {"version": version, "tasks": created})
        return created
