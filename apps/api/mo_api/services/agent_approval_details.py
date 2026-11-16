"""Safe, human-readable preview of what an approval-gated Agent action will do.

Only whitelisted argument fields are projected; task ids are replaced by titles.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from ..agents.tools.registry import sanitize_summary


class ApprovalDetail(BaseModel):
    label: str
    value: str
    kind: str = "text"  # text | quote | rewrite


ACTION_TITLES = {
    "repro.prepare": "准备仓库复现",
    "repro.start": "开始已批准的复现",
    "repro.recover": "准备复现恢复计划",
    "task_manage.create_task": "创建研究任务",
    "research_read.scout_papers": "论文调研补证据",
    "report_manage.request_regeneration": "重新生成报告章节",
    "report_manage.rewrite_sentence": "改写报告中的一句话",
    "report_manage.confirm_report": "确认报告",
    "plan_manage.approve_plan": "批准研究计划",
    "plan_manage.submit_clarifications": "提交计划澄清",
    "plan_manage.request_replan": "请求重新规划",
    "execution_manage.start_execution": "启动研究执行",
    "execution_manage.resolve_step_approval": "处理执行步骤审批",
}


def _section_title(key: str | None) -> str | None:
    if not key:
        return None
    try:
        from .agent_research_facade import _resolve_section_key
        from .report_v3_renderer import _TITLES

        canonical = _resolve_section_key(key) or key
        return _TITLES.get("zh", {}).get(canonical, canonical)
    except Exception:
        return key


def _clean(value: Any, limit: int = 600) -> str:
    text = sanitize_summary(str(value or "").strip(), max_chars=limit)
    return text if isinstance(text, str) else ""


def _task_label(session: Any, task_id: str | None) -> str | None:
    if not task_id or session is None:
        return None
    try:
        from ..storage.repositories import TaskRepository
        from .notebook_service import task_title

        task = TaskRepository(session).get(task_id)
        return task_title(task.goal) if task else None
    except Exception:
        return None


def approval_details(tool_name: str, arguments: dict[str, Any], session: Any = None) -> tuple[str, list[ApprovalDetail]]:
    title = ACTION_TITLES.get(tool_name, "受控研究操作")
    details: list[ApprovalDetail] = []
    task_label = _task_label(session, arguments.get("task_id"))
    if task_label:
        details.append(ApprovalDetail(label="研究任务", value=task_label))
    if tool_name == "repro.prepare":
        from pathlib import PureWindowsPath, PurePosixPath

        source = str(arguments.get("source") or "")
        if arguments.get("source_kind") == "local":
            source = PureWindowsPath(source).name or PurePosixPath(source).name
        details.append(ApprovalDetail(label="来源", value=_clean(source)))
        details.append(ApprovalDetail(label="目标与限制", value=_clean(arguments.get("goal"), 1600)))
        target = arguments.get('verification_target')
        if isinstance(target, dict):
            details.append(ApprovalDetail(label="验收目标", value=_clean(target.get('description'))))
        details.append(ApprovalDetail(label="影响", value="获取并导入独立来源快照，检查环境并生成待审阅计划。不会执行仓库代码；执行计划仍需单独批准。"))
    elif tool_name in {"repro.start", "repro.recover"}:
        details.append(ApprovalDetail(label="复现记录", value=_clean(arguments.get("run_id"))))
        details.append(ApprovalDetail(label="计划版本", value=_clean(arguments.get("plan_version"))))
        details.append(ApprovalDetail(label="计划指纹", value=_clean(arguments.get("plan_hash"))))
        details.append(ApprovalDetail(label="影响", value=(
            "启动此版本的已批准计划，可能调用付费模型。额外命令、安装和下载仍在复现工作台单独确认。"
            if tool_name == "repro.start" else "创建新的待审阅恢复计划，保留已有记录；不会立即重新执行。"
        )))
    elif tool_name == "report_manage.rewrite_sentence":
        section = _section_title(arguments.get("section_key"))
        if section:
            details.append(ApprovalDetail(label="章节", value=section))
        details.append(ApprovalDetail(label="原句", value=_clean(arguments.get("original_sentence")), kind="quote"))
        details.append(ApprovalDetail(label="改写为", value=_clean(arguments.get("rewritten_sentence")), kind="rewrite"))
        if arguments.get("reason"):
            details.append(ApprovalDetail(label="理由", value=_clean(arguments.get("reason"))))
    elif tool_name == "report_manage.request_regeneration":
        if arguments.get("target_kind") == "full":
            details.append(ApprovalDetail(label="范围", value="整份报告"))
        else:
            section = _section_title(arguments.get("target_key"))
            details.append(ApprovalDetail(label="章节", value=section or "未指定"))
        if arguments.get("feedback"):
            details.append(ApprovalDetail(label="修改要求", value=_clean(arguments.get("feedback"))))
    elif tool_name == "research_read.scout_papers":
        if arguments.get("gap_query"):
            details.append(ApprovalDetail(label="检索缺口", value=_clean(arguments.get("gap_query"))))
        section = _section_title(arguments.get("focus_section"))
        if section:
            details.append(ApprovalDetail(label="补强章节", value=section))
        details.append(ApprovalDetail(label="影响", value="联网检索论文并把新证据写入证据账本（付费模型调用）"))
    elif tool_name == "task_manage.create_task":
        details.append(ApprovalDetail(label="研究目标", value=_clean(arguments.get("goal"), 1200)))
        repos = [str(url) for url in (arguments.get("repo_urls") or [])][:5]
        details.append(ApprovalDetail(label="仓库", value="、".join(repos) if repos else "由仓库发现自动补全"))
        details.append(ApprovalDetail(label="影响", value="创建任务并进入计划模式；不会自动开始执行"))
    elif tool_name == "plan_manage.request_replan":
        if arguments.get("reason"):
            details.append(ApprovalDetail(label="调整要求", value=_clean(arguments.get("reason"))))
        details.append(ApprovalDetail(label="影响", value="任务回到计划阶段并生成新计划；你审阅批准新计划后才会重新执行"))
    elif tool_name == "execution_manage.resolve_step_approval":
        details.append(ApprovalDetail(label="决定", value="批准" if arguments.get("approved") else "拒绝"))
    return title, [detail for detail in details if detail.value]
