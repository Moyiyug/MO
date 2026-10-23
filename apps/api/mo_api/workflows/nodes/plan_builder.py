"""plan_builder 节点：规则 mock 生成结构化 Plan（不接真实模型）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from ...services.research_directives import build_directives, clarifying_questions as clarifying_questions_for
from ...models.enums import PlanStepStatus, PlanStepTool, RiskLevel
from ...models.plan import (
    DEFAULT_RUBRIC_WEIGHTS,
    ClarifyingQuestion,
    Plan,
    PlanStep,
    ReportRubric,
)
from ...models.repo_discovery import RepoCandidate
from ..state import MOState


def _step(
    step_id: str,
    node_id: str,
    title: str,
    description: str,
    tool: PlanStepTool,
    risk_level: RiskLevel,
    requires_approval: bool,
    expected_outputs: list[str],
    depends_on: list[str],
    user_editable: bool = True,
) -> PlanStep:
    return PlanStep(
        id=step_id,
        node_id=node_id,
        title=title,
        description=description,
        tool=tool,
        risk_level=risk_level,
        requires_approval=requires_approval,
        expected_outputs=expected_outputs,
        depends_on=depends_on,
        user_editable=user_editable,
        status=PlanStepStatus.PENDING,
    )


def build_plan_from_state(state: MOState) -> Plan:
    """从图状态构建 Plan（纯函数，供节点与单测调用）。"""
    task_id = state["task_id"]
    goal = state.get("goal", "")
    repo_urls = list(state.get("repo_urls") or [])
    paper_urls = list(state.get("paper_urls") or [])
    output_language = state.get("output_language", "zh")
    permissions = dict(state.get("permissions") or {})
    answers = dict(state.get("clarification_answers") or {})

    candidates = [
        RepoCandidate.model_validate(c) for c in (state.get("repo_candidates") or [])
    ]
    raw_note = state.get("discovery_note")
    discovery_note = raw_note if isinstance(raw_note, str) and raw_note else None
    selected = [c for c in candidates if c.selected]
    # 计划步骤数量依据：已选 > 全部候选 > 用户直接提供的 repo_urls
    effective = selected or candidates
    repo_count = len(effective) if effective else len(repo_urls)

    allow_clone = bool(permissions.get("allow_repo_clone", True))
    allow_web = bool(permissions.get("allow_web_search", False))
    allow_smoke = bool(permissions.get("allow_smoke_test", False))

    if candidates and not selected:
        task_summary = f"{goal}（已发现 {len(candidates)} 个候选仓库，待选择调研对象）"
    else:
        task_summary = f"{goal}（调研 {repo_count} 个仓库）"

    confirmed_context = [
        f"研究目标: {goal}",
        f"待调研仓库数量: {repo_count}",
        f"输出语言: {output_language}",
        f"允许克隆仓库: {allow_clone}",
        f"允许联网调研: {allow_web}",
    ]
    if candidates:
        confirmed_context.append(f"自动发现候选仓库: {len(candidates)} 个")
    if effective:
        confirmed_context.append(
            "仓库列表: " + ", ".join(c.repo_name for c in effective[:10])
        )
    elif repo_urls:
        confirmed_context.append("仓库列表: " + ", ".join(repo_urls))

    unknowns: list[str] = []
    clarifying_questions: list[dict] = []

    if candidates and not selected:
        unknowns.append(
            f"已自动发现 {len(candidates)} 个候选仓库，请在计划审阅页勾选 1-5 个作为调研对象"
        )
    if not candidates and not repo_urls:
        unknowns.append("未发现候选仓库且未提供仓库 URL，请补充仓库或调整研究目标")

    research_mode = state.get("research_mode") or "repo"
    contract = dict(state.get("research_contract") or {})
    sources = dict(state.get("clarification_sources") or {})
    if research_mode == "paper_only":
        # Papers are the research object: no repository gate, no repo unknowns.
        unknowns = [u for u in unknowns if "仓库" not in u]
        if not paper_urls and not allow_web:
            unknowns.append("仅论文模式：未提供论文链接且未开启联网检索，将只用公开学术索引按研究目标检索")
        task_summary = f"{goal}（仅论文：{len(paper_urls)} 篇种子论文/文档）"
        confirmed_context[1] = f"研究对象: 仅论文（{len(paper_urls)} 篇种子）"
    elif not paper_urls:
        unknowns.append("未提供论文/文档链接，论文关系可能无法完全确认")
    if contract.get("research_question"):
        confirmed_context.insert(1, f"研究问题: {contract['research_question']}")
    clarifying_questions = clarifying_questions_for(
        template=state.get("template"),
        research_mode=research_mode,
        repo_count=repo_count,
        answers=answers,
        sources=sources,
        contract=contract,
    )
    directives, confirmed_lines, assumptions = build_directives(
        clarifying_questions, research_mode=research_mode, contract=contract
    )
    confirmed_context.extend(confirmed_lines)
    # Defaults are stated, not hidden: they reach the brief and the report boundaries.
    confirmed_context.extend(assumptions)
    unknowns.extend(str(u) for u in (contract.get("unknowns") or []))

    steps: list[PlanStep] = []
    prev_id: str | None = None

    def add(step_id: str, node_id: str, **kwargs) -> None:
        nonlocal prev_id
        depends = [prev_id] if prev_id else []
        steps.append(_step(step_id, node_id, depends_on=depends, **kwargs))
        prev_id = step_id

    paper_only = research_mode == "paper_only"
    if not paper_only:
      add(
        "step_repo_ingest",
        node_id="repo_ingest",
        title="仓库调研",
        description="对选定的候选仓库使用 gitingest 提取 README、依赖、目录结构与关键文件摘要",
        tool=PlanStepTool.REPO_INGEST,
        risk_level=RiskLevel.MEDIUM if not allow_clone else RiskLevel.LOW,
        requires_approval=not allow_clone,
        expected_outputs=["RepoCard", "file_tree_summary"],
      )
      add(
        "step_code_understanding",
        node_id="code_understanding",
        title="代码理解",
        description="识别核心模块、安装路径、运行入口与测试命令",
        tool=PlanStepTool.CODE_UNDERSTANDING,
        risk_level=RiskLevel.LOW,
        requires_approval=False,
        expected_outputs=["entrypoints", "module_map"],
      )
    add(
        "step_paper_research",
        node_id="paper_research",
        title="文献调研" if paper_only else "论文与资料补充",
        description=(
            "基于用户提供的论文链接与 README 关联资料进行补充调研；"
            + ("已允许联网搜索背景资料" if allow_web else "未开启联网搜索，只读取已有资料和公开学术索引")
        ),
        tool=PlanStepTool.PAPER_RESEARCH,
        # 该节点没有执行期审批门：不开联网时它只做只读查询，所以不标记为需要审批。
        risk_level=RiskLevel.MEDIUM,
        requires_approval=False,
        expected_outputs=["paper_context", "material_classification"],
    )
    if not paper_only:
      add(
        "step_repro_eval",
        node_id="reproducibility",
        title="复现评估",
        description="评估安装清晰度、依赖风险、示例与文档质量（静态评估）",
        tool=PlanStepTool.REPRO_EVAL,
        risk_level=RiskLevel.LOW,
        requires_approval=False,
        expected_outputs=["ReproducibilityScore"],
      )

    if not paper_only and repo_count > 1:
        add(
            "step_comparison",
            node_id="comparison_builder",
            title="多仓库对比",
            description="按默认权重生成对比矩阵与场景化推荐",
            tool=PlanStepTool.COMPARISON,
            risk_level=RiskLevel.LOW,
            requires_approval=False,
            expected_outputs=["comparison_matrix"],
        )

    if allow_smoke and not paper_only:
        add(
            "step_sandbox",
            node_id="sandbox_runner",
            title="冒烟测试（可选）",
            description="在审批后于沙箱中执行白名单命令进行 smoke test",
            tool=PlanStepTool.SANDBOX_RUNNER,
            risk_level=RiskLevel.HIGH,
            requires_approval=True,
            expected_outputs=["run_log"],
        )

    add(
        "step_report",
        node_id="report_writer",
        title="报告生成",
        description="生成带 fact/inference/recommendation/pending 标签的结构化报告",
        tool=PlanStepTool.REPORT_WRITER,
        risk_level=RiskLevel.MEDIUM,
        requires_approval=False,  # 报告随计划批准放行，执行时不单独审批
        expected_outputs=["markdown_report"],
        user_editable=False,
    )

    risk_summary = [
        f"步骤「{s.title}」需要用户审批"
        for s in steps
        # 报告生成随计划批准一起放行（费用有硬上限），执行时不会再停下等审批。
        if s.requires_approval and s.node_id != "report_writer"
    ]
    if not risk_summary:
        risk_summary.append("本计划无高风险步骤，但仍需用户批准后方可执行")

    return Plan(
        id=uuid.uuid4().hex,
        task_id=task_id,
        task_summary=task_summary,
        confirmed_context=confirmed_context,
        unknowns=unknowns,
        clarifying_questions=[ClarifyingQuestion.model_validate(q) for q in clarifying_questions],
        proposed_steps=steps,
        report_rubric=ReportRubric(weights=dict(DEFAULT_RUBRIC_WEIGHTS)),
        risk_summary=risk_summary,
        approval_required=True,
        repo_candidates=[] if paper_only else candidates,
        discovery_note=None if paper_only else discovery_note,
        research_mode=research_mode,
        research_directives=directives,
        assumptions=assumptions,
        created_at=datetime.now(timezone.utc),
    )


def plan_builder(state: MOState) -> MOState:
    plan = build_plan_from_state(state)
    return {"plan": plan.model_dump(mode="json")}
