"""Editable proposal brief backed by the proposal's versioned JSON state."""

from datetime import datetime, timezone
import json
import re
import sqlite3

from sqlalchemy import func, update
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from ..models.research_brief import BriefPatch, ResearchBrief
from ..repro.public_view import public_text
from ..repro.service import ReproError
from ..storage.agent_tables import ConversationTable, NotebookNoteTable, NotebookSourceTable, ProposalProjectTable
from .proposal_repro import ProposalReproService
from .proposal_service import ProposalError, ProposalService
from .research_experiments import ResearchExperiments

_SECTIONS = {
    "question": ("研究问题", "研究问题待整理。"),
    "understanding": ("已有认识与来源", "已有认识与来源待整理。"),
    "method": ("拟采用的方法", "方法与对照条件待整理。"),
    "results": ("已执行的实验与结果", "暂无已整理的实验记录。"),
    "conclusion": ("结论与局限", "研究结论待核对。"),
    "next_steps": ("下一步", "下一步待确认。"),
}

_STATUSES = {
    "awaiting_approval": "等待审批", "approved": "已批准，等待开始", "preparing": "准备中",
    "running": "运行中", "needs_user": "等待补充条件", "done": "已结束",
    "failed": "运行失败", "cancelled": "已取消", "blocked": "条件阻断",
    "interrupted": "已中断", "stale": "记录已失效",
}

_NEXT_ACTIONS = {
    "awaiting_approval": "审阅计划中的运行条件、命令和验证目标，再决定是否批准。",
    "approved": "核对已批准的参数，需要测量时显式开始运行。",
    "preparing": "等待准备结束，再检查运行详情。",
    "running": "等待运行结束，再检查日志与测量值。",
    "needs_user": "打开运行详情，补充待确认的条件。",
    "done": "核对测量与原研究问题的对应关系，记录适用条件和局限。",
    "failed": "查看失败日志和阻断条件，决定是否调整方案。",
    "blocked": "查看阻断条件，补齐资源或调整实验设置。",
    "interrupted": "检查中断原因，再决定是否从工作台恢复。",
    "cancelled": "检查取消原因，再决定是否准备新的尝试。",
    "stale": "检查运行记录和证据状态，决定是否准备新的尝试。",
}


def _field(label: str, value: str | list[str] | None) -> str:
    value = "；".join(value) if isinstance(value, list) else value
    return f"**{label}**　{public_text(value)}" if value else ""


def _run_link(run_id: str) -> str:
    return f"[查看运行](/repro/{run_id})" if re.fullmatch(r"[a-z0-9]{1,40}", run_id) else ""


def _clean_edit(value: str) -> str:
    parts = re.split(r"(\]\(/repro/[a-z0-9]{1,40}\))", value)
    parts[::2] = [public_text(part) for part in parts[::2]]
    return "".join(parts)


def _observation(run_id: str, title: str, status: str, detail: str = "", refs: list[str] | None = None,
                 interpretation: str = "", evidence_missing: bool = False) -> dict:
    return {
        "run_id": run_id,
        "status": status,
        "content": f"- {public_text(title)} · {_STATUSES.get(status, '请查看详情')} {_run_link(run_id)}"
                   + (f"\n  {public_text(detail)}" if detail else ""),
        "evidence_ids": refs or [],
        "interpretation": public_text(interpretation) if refs else "",
        "evidence_missing": evidence_missing,
    }


class ResearchBriefService:
    def __init__(self, session: Session):
        self.session = session
        self.proposals = ProposalService(session)

    def _runs(self, cid: str, experiments: list[dict]) -> list[dict]:
        observations = []
        for experiment in experiments:
            for version in experiment["versions"]:
                name = f'{version["spec"]["title"]}（方案 v{version["revision"]}）'
                if version["differences"]:
                    name += "（研究条件已变化）"
                for run in version["runs"]:
                    result = run["result"]
                    refs, interpretation = [], ""
                    detail = run["error"] or "当前没有可核查测量。"
                    if result:
                        prefix = f'research-run:{run["id"]}:{result["evidence"]["step_id"]}'
                        refs = [prefix]
                        values = "，".join(f'{method["label"]} {method["mean"]:.4g} {result["unit"]}'
                                           for method in result["methods"])
                        detail = (f'已核查观测（重复 {result["repeats"]} 次）｜{result["metric_label"]}：{values}。'
                                  f'{result["metric_definition"]}')
                        interpretation = " ".join(filter(None, (
                            result["comparison"].get("summary"), result["comparison"].get("scope"),
                            version["review"].get("conditions", {}).get("limitation"),
                        )))
                    elif run["evidence_missing"]:
                        detail = "运行证据现不可核查。"
                    observations.append(_observation(
                        run["id"], name, run["status"], detail, refs, interpretation, run["evidence_missing"],
                    ))
        repro = ProposalReproService(self.session)
        for item in repro.list(cid):
            try:
                run = repro.inspect(cid, item["run_id"])
            except ReproError as exc:
                if exc.code != "RUN_NOT_FOUND":
                    raise
                continue
            refs = run.get("evidence_ids", []) if run.get("evidence_status") == "verified" and run.get("verification") else []
            detail = (run.get("finding") or "运行的验证目标具有可核查日志。") if refs else (
                run.get("evidence_notice") or run.get("error") or "当前没有可核查测量。"
            )
            observations.append(_observation(
                run["run_id"], run.get("title") or "仓库复现", run["status"], detail, refs,
                evidence_missing=run.get("evidence_status") == "unavailable",
            ))
        return observations

    def _generate(self, row: ProposalProjectTable) -> dict:
        cid = row.conversation_id
        draft = self.proposals.research_draft(row)
        fields = {key: item["value"] for key, item in draft["fields"].items()}
        contract = row.state.get("contract", {})
        guided = row.state.get("mode", "guided") == "guided"
        sources = list(self.session.exec(select(NotebookSourceTable).where(
            NotebookSourceTable.conversation_id == cid, NotebookSourceTable.enabled == True,
            NotebookSourceTable.status == "ready",
        ).order_by(NotebookSourceTable.ordinal)).all())
        notes = self.session.exec(select(NotebookNoteTable).where(
            NotebookNoteTable.conversation_id == cid, NotebookNoteTable.status == "ready",
            NotebookNoteTable.origin == "manual",
        ).order_by(NotebookNoteTable.updated_at.desc(), NotebookNoteTable.id).limit(5)).all()
        experiments = ResearchExperiments(self.session).list(cid)["experiments"]
        method = [
            _field("假设", fields.get("hypothesis")), _field("比较", fields.get("comparison")),
            _field("指标", fields.get("metric")), _field("约束", fields.get("constraints")),
            _field("成功条件", contract.get("success_criteria")), _field("范围", contract.get("scope")),
        ]
        for item in experiments:
            latest = item["versions"][-1]
            spec = latest["spec"]
            review = latest["review"]
            methods = review.get("methods", {})
            labels = review.get("settings_labels", {})
            comparison = [methods.get(part, {}).get("label", part)
                          for part in (spec.get("baseline"), spec.get("method")) if part]
            method.extend([
                _field(f'实验提案 v{latest["revision"]}', spec["title"]),
                _field("对照与拟用方法", comparison),
                _field("实验参数", [f"{labels.get(key, key)}＝{value}" for key, value in sorted(spec["settings"].items())]),
                _field("方案依据", spec["rationale"]),
                _field("待补条件", review.get("blockers")),
            ])
        sections = {
            "question": [public_text((contract.get("research_question") if guided else fields["question"]) or row.seed)],
            "understanding": [_field("研究背景", fields.get("context")), _field("当前假设", contract.get("assumptions")),
                              *[f"- [S{source.ordinal}] {public_text(source.title)}" for source in sources],
                              *[_field("用户笔记", f"{note.title}：{note.content[:600]}") for note in notes]],
            "method": method,
            "next_steps": [_field("待回答的问题", fields.get("open_questions")),
                           _field("待核对条件", contract.get("unknowns"))],
        }
        return {
            "generated": {key: "\n\n".join(filter(None, lines)) for key, lines in sections.items()},
            "runs": self._runs(cid, experiments),
        }

    def _render(self, stored: dict, current_runs: list[dict] | None = None) -> ResearchBrief:
        generated = dict(stored.get("generated", {}))
        observations = stored.get("runs", [])
        warnings, refs, results, conclusions = [], [], [], []
        current = {run["run_id"]: run for run in current_runs} if current_runs is not None else None
        for item in observations:
            if item["evidence_ids"] and current is not None and current.get(item["run_id"]) != item:
                warnings.append(f'运行 {item["run_id"]} 的已保存证据现无法核对，请刷新简报。')
                results.append(f'- 运行证据待核对。{_run_link(item["run_id"])}')
                continue
            results.append(item["content"])
            if item.get("evidence_missing"):
                warnings.append(f'运行 {item["run_id"]} 的证据现无法核对。')
            refs.extend(item["evidence_ids"])
            if item["interpretation"]:
                conclusions.append(f'- {item["interpretation"]} {_run_link(item["run_id"])}')
        if stored.get("version"):
            generated["results"] = "\n".join(results) or "暂无关联的实验运行记录。"
            conclusions.append("现有结果仅适用于对应运行的条件。整体研究结论待人工核对。" if refs else
                               "目前缺少可核查的实验结果，研究结论待定。")
            generated["conclusion"] = "\n\n".join(conclusions)
            if not generated.get("next_steps"):
                if observations:
                    steps = []
                    for item in observations:
                        action = _NEXT_ACTIONS.get(item.get("status"), "打开运行详情，核对当前状态。")
                        if item.get("status") == "done" and (
                            not item["evidence_ids"] or (current is not None and current.get(item["run_id"]) != item)
                        ):
                            action = "检查日志与运行证据是否可读，再判断结果。"
                        steps.append(f'- {action} {_run_link(item["run_id"])}')
                    generated["next_steps"] = "\n".join(steps)
                else:
                    generated["next_steps"] = "确认比较对象、指标和资源约束，再准备一份可审阅的实验计划。"
        edits = stored.get("edits", {})
        sections, markdown = [], ["# 研究简报"]
        if warnings:
            markdown.extend(f"> {warning}" for warning in warnings)
        for key, (title, placeholder) in _SECTIONS.items():
            auto = generated.get(key) or placeholder
            content = edits.get(key, auto)
            edited = key in edits
            sections.append({"key": key, "title": title, "content": content, "generated_content": auto, "edited": edited})
            label = "\n\n> 用户编辑内容" if edited else ""
            markdown.append(f"## {title}{label}\n\n{content}")
        return ResearchBrief(version=stored.get("version", 0), updated_at=stored.get("updated_at"), sections=sections,
                             markdown="\n\n".join(markdown) + "\n", evidence_ids=list(dict.fromkeys(refs)), warnings=warnings)

    def get(self, cid: str) -> ResearchBrief:
        stored = self.proposals.require(cid).state.get("brief", {})
        if any(run["evidence_ids"] for run in stored.get("runs", [])):
            experiments = ResearchExperiments(self.session).list(cid)["experiments"]
            return self._render(stored, self._runs(cid, experiments))
        return self._render(stored)

    def refresh(self, cid: str) -> ResearchBrief:
        return self._save(cid, None)

    def patch(self, cid: str, body: BriefPatch) -> ResearchBrief:
        return self._save(cid, body)

    def _save(self, cid: str, body: BriefPatch | None) -> ResearchBrief:
        for _ in range(3):
            row = self.proposals.require(cid)
            self.proposals.ensure_editable(cid)
            self.session.refresh(row)
            row_id, updated_at = row.id, row.updated_at
            stored = row.state.get("brief", {})
            version = stored.get("version", 0)
            if body is not None and body.base_version != version:
                break
            edits = dict(stored.get("edits", {}))
            if body is not None:
                for key, value in body.sections.items():
                    if value is None:
                        edits.pop(key, None)
                    else:
                        edits[key] = _clean_edit(value)
                generated = {key: stored[key] for key in ("generated", "runs") if key in stored}
            else:
                generated = self._generate(row)
            next_state = {**generated, "edits": edits}
            if version and all(stored.get(key) == value for key, value in next_state.items()):
                return self.get(cid)
            if body is not None and not version and not edits:
                return self.get(cid)
            now = datetime.now(timezone.utc)
            final = {**next_state, "version": version + 1, "updated_at": now.isoformat()}
            stmt = update(ProposalProjectTable).where(
                ProposalProjectTable.id == row_id,
                ProposalProjectTable.updated_at == updated_at,
                func.coalesce(func.json_extract(ProposalProjectTable.state, "$.brief.version"), 0) == version,
                select(ConversationTable.id).where(
                    ConversationTable.id == cid, ConversationTable.status != "archived",
                ).exists(),
            ).values(state=func.json_set(ProposalProjectTable.state, "$.brief",
                                         func.json(json.dumps(final, ensure_ascii=False))),
                     updated_at=now).execution_options(synchronize_session=False)
            try:
                if self.session.exec(stmt).rowcount == 1:
                    self.proposals._event(row, "brief_edit" if body is not None else "brief_refresh", final)
                    return self.get(cid)
            except OperationalError as exc:
                if (getattr(exc.orig, "sqlite_errorcode", 0) or 0) & 0xFF != sqlite3.SQLITE_BUSY:
                    raise
            self.session.rollback()
        raise ProposalError("BRIEF_CONFLICT", "研究简报刚有其他修改，请重新读取后再试。")
