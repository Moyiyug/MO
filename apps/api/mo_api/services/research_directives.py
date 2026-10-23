"""Clarification answers → research directives the execution and report actually read.

Before this module a clarification answer only became one line of ``confirmed_context`` text and no
execution node looked at it. Now every answer (or the default the user accepted with 不知道) becomes
a structured directive: paper research ranks its questions by ``focus``, synthesis and the report get
the directive block, and defaults the user never confirmed are listed as assumptions.
"""

from __future__ import annotations

from typing import Any

FOCUS_OPTIONS = {
    "mechanism": "方法原理与机制",
    "engineering": "工程实现与可用性",
    "results": "实验结果与可复现性",
    "gaps": "研究空白与可做方向",
}
COMPARISON_OPTIONS = ["可复现性", "工程成熟度", "研究价值", "综合对比"]
DEFAULT_FOCUS = {
    "research_landscape": "gaps",
    "literature_review": "gaps",
    "method_selection": "mechanism",
    "experiment_planning": "results",
    "reproduction_review": "results",
}

# Focus → what paper research asks first (appended to the goal question).
FOCUS_QUESTION = {
    "mechanism": "核心方法的原理、关键假设和与其他方法的本质区别是什么？",
    "engineering": "实现上有哪些工程取舍、依赖和可用性限制？",
    "results": "主要实验结果、数据集、指标和复现条件是什么？结果是否可复现？",
    "gaps": "现有工作还没解决什么问题？哪些方向证据不足、值得研究？",
}


def focus_key(answer: str | None) -> str | None:
    if not answer:
        return None
    for key, label in FOCUS_OPTIONS.items():
        if answer.strip() in {key, label}:
            return key
    return None


def clarifying_questions(
    *,
    template: str | None,
    research_mode: str,
    repo_count: int,
    answers: dict[str, str],
    sources: dict[str, str],
    contract: dict[str, Any],
) -> list[dict[str, Any]]:
    """Soft questions: every one has a recommended answer, so 不知道 never blocks the plan."""
    questions: list[dict[str, Any]] = []
    default_focus = FOCUS_OPTIONS[DEFAULT_FOCUS.get(template or "", "mechanism")]
    questions.append(
        {
            "id": "research_focus",
            "question": "这次研究最想弄清哪一类问题？",
            "options": list(FOCUS_OPTIONS.values()),
            "recommended_answer": default_focus,
            "why": "决定论文调研先问什么、报告先写什么。",
            "affects": ["execution", "report"],
            "answer": answers.get("research_focus"),
            "answer_source": sources.get("research_focus") if answers.get("research_focus") else None,
            "required": False,
        }
    )
    if research_mode != "paper_only" and repo_count > 1:
        questions.append(
            {
                "id": "comparison_focus",
                "question": "多个仓库的对比重点是什么？（如可复现性、工程成熟度、研究价值）",
                "options": list(COMPARISON_OPTIONS),
                "recommended_answer": "综合对比",
                "why": "决定对比矩阵的维度权重和报告的推荐依据。",
                "affects": ["execution", "report"],
                "answer": answers.get("comparison_focus"),
                "answer_source": sources.get("comparison_focus") if answers.get("comparison_focus") else None,
                "required": True,
            }
        )
    if not contract.get("success_criteria"):
        questions.append(
            {
                "id": "success_criteria",
                "question": "报告做到什么程度算有用？",
                "options": ["能说清各方法差异并给出选择建议", "能列出可做的研究方向", "能判断是否值得复现"],
                "recommended_answer": "能说清各方法差异并给出选择建议",
                "why": "写进研究简报的成功标准，报告结尾逐条对照。",
                "affects": ["report"],
                "answer": answers.get("success_criteria"),
                "answer_source": sources.get("success_criteria") if answers.get("success_criteria") else None,
                "required": False,
            }
        )
    return questions


def build_directives(
    questions: list[dict[str, Any]],
    *,
    research_mode: str,
    contract: dict[str, Any],
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Return (directives, confirmed lines, assumptions) from answered or defaulted questions."""
    directives: dict[str, Any] = {"research_mode": research_mode}
    confirmed: list[str] = []
    assumptions: list[str] = []
    for q in questions:
        answer = q.get("answer")
        source = q.get("answer_source")
        if not answer:
            answer = q.get("recommended_answer")
            source = "default"
        if not answer:
            continue
        directives[q["id"]] = answer
        label = {"research_focus": "研究重点", "comparison_focus": "对比重点", "success_criteria": "成功标准"}.get(q["id"], q["id"])
        if source == "user":
            confirmed.append(f"{label}: {answer}")
        else:
            assumptions.append(f"{label}: {answer}（默认值，用户未确认）")
    key = focus_key(directives.get("research_focus"))
    if key:
        directives["focus_key"] = key
    for field in ("research_question", "scope", "exclusion_criteria", "must_cover"):
        if contract.get(field):
            directives[field] = contract[field]
    for item in contract.get("success_criteria") or []:
        confirmed.append(f"成功标准: {item}")
    for item in contract.get("assumptions") or []:
        assumptions.append(f"{item}（来自开题契约）")
    return directives, confirmed, assumptions


def directive_block(directives: dict[str, Any] | None) -> str:
    """Prompt tail (never in a shared prefix) describing what the user asked this research to do."""
    if not directives:
        return ""
    lines = []
    if directives.get("research_question"):
        lines.append(f"研究问题：{directives['research_question']}")
    if directives.get("research_focus"):
        lines.append(f"研究重点：{directives['research_focus']}")
    if directives.get("comparison_focus"):
        lines.append(f"对比重点：{directives['comparison_focus']}")
    if directives.get("success_criteria"):
        lines.append(f"成功标准：{directives['success_criteria']}")
    for field, label in (("scope", "范围"), ("exclusion_criteria", "排除"), ("must_cover", "必须覆盖")):
        value = directives.get(field)
        if value:
            lines.append(f"{label}：{'；'.join(value) if isinstance(value, list) else value}")
    return "\n".join(lines)


def focus_question(directives: dict[str, Any] | None) -> str | None:
    key = (directives or {}).get("focus_key")
    return FOCUS_QUESTION.get(key) if key else None
