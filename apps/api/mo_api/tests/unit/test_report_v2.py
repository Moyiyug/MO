"""Report v2 功能测试（Phase A-F）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlmodel import Session

from mo_api.models.enums import (
    ClaimLabel,
    EvidenceStrength,
    OutputLanguage,
    SourceType,
    TaskStatus,
)
from mo_api.models.evidence import EvidenceItem
from mo_api.models.plan import Plan
from mo_api.models.repo import RepoCard
from mo_api.models.report import (
    REPORT_SECTION_KEYS,
    EvidenceAppendixGroup,
    KeyFinding,
    ScenarioRecommendation,
    Report,
    ReportSection,
)
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_service import ReportService
from mo_api.storage.tables import TaskTable


def _seed_task(session: Session, task_id: str) -> None:
    row = TaskTable(
        id=task_id,
        goal="测试目标",
        repo_urls=["https://github.com/owner/repo-a"],
        paper_urls=[],
        output_language="zh",
        template=None,
        permissions={"allow_repo_clone": True},
        status=TaskStatus.REPORT_DRAFT.value,
    )
    session.add(row)
    session.commit()


def _make_task(task_id: str = "t-report") -> TaskResponse:
    now = datetime.now(timezone.utc)
    return TaskResponse(
        task_id=task_id,
        goal="测试目标",
        status=TaskStatus.REPORT_DRAFT,
        repo_urls=["https://github.com/owner/repo-a"],
        paper_urls=[],
        output_language=OutputLanguage.ZH,
        permissions=TaskPermissions(),
        created_at=now,
        updated_at=now,
    )


def _valid_v2_gateway() -> MagicMock:
    """返回能通过 Phase 3 校验的 mock gateway。"""

    async def _complete(profile, messages, **kwargs):
        content = messages[0]["content"]
        if "MO 报告章节编辑器" in content:
            return (
                '{"summary":"摘要","reader_markdown":"润色后的正文","warnings":[]}'
            )
        if "MO 最终报告编辑器" in content:
            return (
                "# MO 深度调研报告\n\n"
                "## 结论先行\n\n"
                "基于对候选仓库的深入分析、资料调研和对比矩阵评估，本次研究的核心判断是："
                "候选方案在技术路线、工程成熟度和适用场景上各有侧重，暂无可无脑推荐的单一最优方案。"
                "用户需结合具体场景需求和资源条件做出最终选型判断，本报告仅提供基于当前证据的综合分析。\n\n"
                "## 为什么是这个判断\n\n"
                "此判断基于仓库分析、代码结构解读、PaperQA 资料调研以及多维度对比矩阵的系统评估。"
                "虽然静态评估提供了较为全面的分析基础，但由于缺少实际运行日志，复现相关的结论仅属于静态推断。\n\n"
                "## 候选方案如何理解\n\n"
                "各候选方案在核心抽象、技术栈选择和目标场景方面存在明显差异。"
                "通过仓库档案分析，每个方案都有其独特的设计哲学和适用边界。\n\n"
                "## 关键权衡\n\n"
                "在选择方案时需要重点关注工程成熟度与前沿创新的平衡、"
                "文档完整度与社区活跃度的关系、以及复现难易度与技术复杂度的矛盾。\n\n"
                "## 不确定性与边界\n\n"
                "本次研究存在以下不确定性和边界：复现评估均为静态分析，未经实际运行验证；"
                "部分证据为弱证据或模型推断，需要人工审核确认；对比矩阵的权重设置可能影响排名。\n\n"
                "## 下一步验证路线\n\n"
                "建议对排名靠前的仓库进行实际安装和冒烟测试验证；"
                "补充弱证据相关的文档和代码验证；结合具体业务场景进行概念验证开发。\n"
            )
        if "研究综合" in content or "research synthesis" in content.lower():
            return (
                '{"thesis":"初步判断测试目标相关技术方案各有侧重。",'
                '"key_insights":["洞察1"],'
                '"repo_interpretations":{"repo-a":"已采集"},'
                '"tradeoffs":["权衡1"],'
                '"uncertainty":["不确定性1"],'
                '"next_questions":["下一步1"],'
                '"evidence_ids":[]}'
            )
        if "执行摘要" in content or "execution summary" in content.lower():
            return "执行叙述。"
        if "技术路线" in content or "technical route" in content.lower():
            return "技术叙述。"
        return "叙述。"

    async def _complete_recipe(recipe_id, messages, **kwargs):
        return await _complete(None, messages, **kwargs)

    gateway = MagicMock()
    gateway.complete_recipe = AsyncMock(side_effect=_complete_recipe)
    return gateway


# -- Schema backward compatibility --

def test_report_v2_fields_are_optional() -> None:
    """旧 JSON 不含 v2 字段时仍可正常解析。"""
    report = Report(
        id="r1",
        task_id="t1",
        sections=[],
        pending_warnings=[],
        generated_at=datetime.now(timezone.utc),
        markdown="# test",
    )
    # v2 字段应为默认值
    assert report.report_version == "v2"
    assert report.executive_summary is None
    assert report.key_findings == []
    assert report.recommendation_summary == []
    assert report.evidence_appendix_groups == []


def test_report_section_v2_fields_are_optional() -> None:
    """旧 JSON 不含 v2 字段时仍可解析。"""
    section = ReportSection(
        key="test",
        title="Test",
        markdown="# test",
    )
    assert section.summary is None
    assert section.evidence_ids == []
    assert section.metadata == {}


def test_report_v2_fields_serialize() -> None:
    """v2 字段应出现在 model_dump 中。"""
    report = Report(
        id="r1",
        task_id="t1",
        sections=[],
        pending_warnings=[],
        generated_at=datetime.now(timezone.utc),
        markdown="# test",
        executive_summary="Executive summary",
        key_findings=[
            KeyFinding(title="Finding", summary="summary", label=ClaimLabel.INFERENCE)
        ],
        recommendation_summary=[
            ScenarioRecommendation(scenario="demo", recommendation="try repo A", rationale="easy setup")
        ],
        evidence_appendix_groups=[
            EvidenceAppendixGroup(key="repo_file", title="Repos", evidence_ids=["e1"])
        ],
    )
    d = report.model_dump(mode="json")
    assert d["report_version"] == "v2"
    assert d["executive_summary"] == "Executive summary"
    assert len(d["key_findings"]) == 1
    assert len(d["recommendation_summary"]) == 1
    assert len(d["evidence_appendix_groups"]) == 1


# -- Generate v2 report --

@pytest.mark.asyncio
async def test_generate_v2_report_has_v2_fields(engine) -> None:
    """v2 报告应包含 executive_summary 等新字段。"""
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    fake_gateway = _valid_v2_gateway()

    with Session(engine) as session:
        service = ReportService(session, gateway=fake_gateway)
        report = await service.generate_async(task_id)

    assert report.report_version == "v2"
    assert report.executive_summary is not None
    assert len(report.executive_summary) > 0


@pytest.mark.asyncio
async def test_generate_v2_has_all_13_sections(engine) -> None:
    """v2 报告仍输出 13 个章节。"""
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    fake_gateway = _valid_v2_gateway()

    with Session(engine) as session:
        service = ReportService(session, gateway=fake_gateway)
        report = await service.generate_async(task_id)

    section_keys = [s.key for s in report.sections]
    assert section_keys == REPORT_SECTION_KEYS


# -- Evidence appendix --

def test_evidence_appendix_groups_by_source_type() -> None:
    """组装层按 source_type 输出分组标题，并保留两类证据 id。"""
    now = datetime.now(timezone.utc)
    items = [
        EvidenceItem(
            id="e-repo",
            task_id="t-report",
            source_type=SourceType.REPO_FILE,
            source_uri="https://github.com/owner/repo-a",
            locator="README.md",
            quote_or_summary="仓库提供安装说明",
            strength=EvidenceStrength.STRONG,
            created_at=now,
        ),
        EvidenceItem(
            id="e-paper",
            task_id="t-report",
            source_type=SourceType.PAPER,
            source_uri="https://arxiv.org/abs/0000.00000",
            quote_or_summary="论文描述评测协议",
            strength=EvidenceStrength.MEDIUM,
            created_at=now,
        ),
    ]
    section, warnings = ReportService(MagicMock())._section_evidence_references(
        task=_make_task(),
        plan=None,
        events=[],
        repo_cards=[],
        evidence_items=items,
    )

    assert warnings == []
    assert "### 仓库文件证据" in section.markdown
    assert "### 论文 / 文档" in section.markdown
    assert "e-repo" in section.evidence_ids
    assert "e-paper" in section.evidence_ids
    assert {claim.evidence_ids[0] for claim in section.claims if claim.evidence_ids} >= {
        "e-repo",
        "e-paper",
    }


# -- Recommendation always requires_user_review --

@pytest.mark.asyncio
async def test_recommendation_claims_require_user_review(engine) -> None:
    """推荐 claim 必须 requires_user_review=True 或为 pending。"""
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    fake_gateway = _valid_v2_gateway()

    with Session(engine) as session:
        service = ReportService(session, gateway=fake_gateway)
        report = await service.generate_async(task_id)

    rec_section = next(s for s in report.sections if s.key == "recommendation")
    for claim in rec_section.claims:
        if claim.label is ClaimLabel.RECOMMENDATION:
            assert claim.requires_user_review is True, f"Recommendation should require review: {claim.claim}"
        # 非 pending claim 应有 evidence_ids
        if claim.label is not ClaimLabel.PENDING:
            assert claim.evidence_ids, f"Non-pending claim must have evidence: {claim.label}"


# -- Static repro assessment --

@pytest.mark.asyncio
async def test_no_repro_success_without_run_log(engine) -> None:
    """无 run_log 时整份报告不得声称复现成功。"""
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    fake_gateway = _valid_v2_gateway()

    with Session(engine) as session:
        service = ReportService(session, gateway=fake_gateway)
        report = await service.generate_async(task_id)
        context = ReportContextService(session).build(task_id)

    assert all(item.source_type is not SourceType.RUN_LOG for item in context.evidence_items)
    forbidden = ["复现成功", "已复现", "smoke test passed", "运行通过"]
    repro_section = next(s for s in report.sections if s.key == "reproducibility")
    for word in forbidden:
        assert word not in report.markdown, f"Should not contain '{word}' without run_log"
        assert word not in repro_section.markdown, f"reproducibility should not contain '{word}'"


@pytest.mark.asyncio
async def test_execution_summary_strips_repro_success_without_run_log() -> None:
    """执行摘要在无 run_log 时替换模型输出中的复现成功措辞。"""
    gateway = MagicMock()
    gateway.complete_recipe = AsyncMock(
        return_value="仓库已实际运行并复现成功，实测通过。"
    )
    section, _ = await ReportService(MagicMock(), gateway=gateway)._section_execution_summary(
        task=_make_task(),
        events=[],
        evidence_items=[],
    )
    assert "未记录 run_log" in section.markdown
    assert "仓库已实际运行并复现成功" not in section.markdown
    assert "实测通过" not in section.markdown
    assert "已实际运行" not in section.markdown
    assert "完成静态复现性评估" in section.markdown
    for line in section.markdown.splitlines():
        if "复现成功" in line:
            assert "不代表" in line


# -- Risks grouped --

def test_risks_section_has_grouped_content() -> None:
    """风险章节按影响写入分组标题，而不是只检查章节存在。"""
    now = datetime.now(timezone.utc)
    plan = Plan(
        id="plan-t-report",
        task_id="t-report",
        task_summary="已确认研究目标",
        unknowns=["未确认是否有 GPU"],
    )
    cards = [
        RepoCard(
            id="card-1",
            task_id="t-report",
            repo_url="https://github.com/owner/repo-a",
            repo_name="repo-a",
            summary="候选仓库",
            risks=["依赖过旧", "license 不兼容", "评估分数波动"],
        )
    ]
    evidence = [
        EvidenceItem(
            id="e-weak",
            task_id="t-report",
            source_type=SourceType.REPO_FILE,
            source_uri="https://github.com/owner/repo-a",
            quote_or_summary="缺少测试文档",
            strength=EvidenceStrength.WEAK,
            created_at=now,
        )
    ]
    section, warnings = ReportService(MagicMock())._section_risks(
        task=_make_task(),
        plan=plan,
        events=[],
        repo_cards=cards,
        evidence_items=evidence,
    )

    for heading in (
        "### 阻塞型风险",
        "### 结果可信度风险",
        "### 工程集成风险",
        "### 维护/依赖风险",
        "### 证据不足风险",
    ):
        assert heading in section.markdown
    assert "未确认是否有 GPU" in section.markdown
    assert "license 不兼容" in section.markdown
    assert "依赖过旧" in section.markdown
    assert any("未知待澄清" in warning for warning in warnings)
    assert any("弱/缺失证据" in warning for warning in warnings)
