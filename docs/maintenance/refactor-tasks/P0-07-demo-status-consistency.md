# P0-07 Demo 走通“阅读版报告 → 确认 → DONE”（轻量方案 A）

> 阶段：P0。对应：主文档 ARCH-006 的 P0 切片。前置：无。规模：S。**产品决定已确认（2026-10-09）**：项目负责人选择**轻量版方案 A**：Demo 要能走通流程，不要求内容精致。

## 1. 目标

现在 Demo 任务同时宣称“已完成（`DONE`）”和“报告不能阅读（只有 `draft` 快照）”。本任务让 Demo 种子：

1. 用**固定的最小 fixture 文本**（不调用任何模型）生成一份 `reader_ready` 快照，并通过确定性质量门；
2. 通过现有 `ReportService.confirm_report` 正式确认；
3. 最终任务为 `DONE`，最新快照为 `confirmed`。

只求“流程能走通”，文本可以很简短。不做方案 B（停在 `REPORT_DRAFT`）。

## 2. 背景

- 种子直接把任务写成 `DONE`：`apps/api/mo_api/demo/fixtures/demo_task_data.py:359`。
- `DemoService.seed_demo_task`（`apps/api/mo_api/services/demo_service.py:27-67`）每次启动都会被 `main.py:72` 调用：覆盖任务行（`:32-40`），再调用 `generate_for_workflow` 生成 `draft` 快照（`:62-65`），返回 `TaskStatus.DONE`（`:67`）。
- 状态机：`DONE → REPORT_DRAFT` 非法，所以 fixture 不能再写 `DONE`，要写 `REPORT_DRAFT`，再按 `REPORT_DRAFT → REVIEW_REQUIRED → DONE` 推进。
- `ReportService.confirm_report`（`apps/api/mo_api/services/report_service.py:407-503`）要求：任务为 `REVIEW_REQUIRED`；最新快照 `reader_ready`，章节键与 `CANONICAL_SECTION_KEYS` 顺序一致；所有 `ArtifactType` 引用有效；存在该快照对应、`deterministic_gate_passed=True` 且未被阻断的质量评估。满足后转 `DONE` 并把快照标为 `confirmed`。
- 已离线验证（2026-10-09，在 master `a2d6c98` 上用临时测试跑通，测试已删除）：按下面 §4 的做法，质量门 `is_blocked=False`、`deterministic_gate_passed=True`，`confirm_report` 返回 `DONE`，最新快照 v2 `confirmed` 且 `reader_ready=True`。连续种子两次，如果没有 §4 第 4 步的“已完成则跳过”判断，会多出一个 v3 快照；所以需要这个判断。
- 可参考的现成写法：`apps/api/mo_api/tests/unit/test_reader_report_renderer.py:42-110`（`_outline()`、`_drafts()`）。
- 前端仅 `apps/web/src/api/demo.ts:7-12` 调用种子接口，不依赖具体状态。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/demo/fixtures/demo_reader_report.py` | 固定的大纲与 8 章草稿 |
| `apps/api/mo_api/demo/fixtures/demo_task_data.py` | `:359` 改为 `TaskStatus.REPORT_DRAFT.value` |
| `apps/api/mo_api/services/demo_service.py` | 已完成则跳过；`generate_for_workflow` 之后补全阅读版、确认；返回 `DONE` |
| `apps/api/mo_api/tests/integration/test_demo_fixtures.py` | 更新版本数断言；新增一致性、幂等、确认接口测试 |
| `docs/context/MO_Process.md` | 追加完成记录（AGENTS.md 规则），写明产品决定 |

## 4. 逐步修改

1. 新建 `apps/api/mo_api/demo/fixtures/demo_reader_report.py`：

```python
"""Demo 阅读版报告的固定大纲与章节草稿（不调用模型，只为走通确认流程）。"""

from __future__ import annotations

from ...models.enums import ClaimLabel
from ...models.reader_report import (
    NarrativeClaimAnchor,
    NarrativeParagraph,
    NarrativeSectionDraft,
    NarrativeSupportRelationship,
    ReaderReportChapterPlan,
    ReaderReportOutline,
)
from ...models.report_v3 import CANONICAL_SECTION_KEYS, ReportConclusionStatus
from ...models.research_artifact import ArtifactType

DEMO_SECTION_TITLES = {
    "conclusion": "结论",
    "problem_framing": "问题界定",
    "research_landscape": "研究全景",
    "method_comparison": "方法比较",
    "gaps_and_contradictions": "缺口与矛盾",
    "experiment_plan": "实验计划",
    "decision_path": "决策路径",
    "limitations_and_references": "局限与证据引用",
}


def build_demo_outline() -> ReaderReportOutline:
    return ReaderReportOutline(
        title="Demo：两条实现路线的选择",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["理解证据如何约束结论"],
        prerequisite_concepts=["科研证据"],
        core_terms=["机制", "权衡"],
        central_question="哪条路线更适合当前研究？",
        argument_thesis="结论必须随证据强度调整。",
        chapter_plans=[
            ReaderReportChapterPlan(
                section_key=key,
                purpose="解释本章作用",
                questions=["本章回答什么？"],
                concepts=["关键概念"],
                allowed_artifact_types=list(ArtifactType),
                required_claim_ids=[],
                required_evidence_topics=["核心依据"],
                planned_examples=["教学示例"],
                forbidden_overclaims=["不要夸大结论"],
                required_ideas=["概念、机制与影响"],
            )
            for key in CANONICAL_SECTION_KEYS
        ],
        common_misconceptions=["仓库热度等于研究质量"],
        expected_conclusion_status=ReportConclusionStatus.CONDITIONAL,
        evidence_gap_summary=["补充同条件对照实验"],
        language="zh",
    )


def build_demo_drafts(claim_id: str, evidence_ids: list[str]) -> dict[str, NarrativeSectionDraft]:
    drafts: dict[str, NarrativeSectionDraft] = {}
    for index, key in enumerate(CANONICAL_SECTION_KEYS, start=1):
        anchor = f"demo-p-{index}"
        drafts[key] = NarrativeSectionDraft(
            section_key=key,
            title=DEMO_SECTION_TITLES[key],
            lead="本章给出简短导语（Demo 固定文本）。",
            paragraphs=[
                NarrativeParagraph(
                    anchor=anchor,
                    text=(
                        f"第{index}章先界定概念，再解释机制，比较两条路线的性能与成本，"
                        "保留不确定性，并说明对项目选择的影响。"
                    ),
                )
            ],
            claim_anchors=[
                NarrativeClaimAnchor(
                    paragraph_anchor=anchor,
                    claim_id=claim_id,
                    evidence_ids=list(evidence_ids),
                    label=ClaimLabel.INFERENCE,
                    relationship=NarrativeSupportRelationship.SUPPORT,
                )
            ],
        )
    return drafts
```

   在 `apps/api/mo_api/demo/fixtures/__init__.py` 里导出 `build_demo_outline`、`build_demo_drafts`（加到 import 与 `__all__`）。

2. `demo_task_data.py:359` → `"status": TaskStatus.REPORT_DRAFT.value,`。

3. `demo_service.py` 新增 import：

```python
from ..demo.fixtures import build_demo_drafts, build_demo_outline
from ..models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    ReportConclusionStatus,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from ..storage.report_v3_repository import ReportQualityEvaluationRepository, ReportSnapshotRepository
from ..storage.research_artifact_repository import ResearchArtifactRepository
from .reader_report_renderer import ReaderReadyReportRenderer
from .research_quality import ReportQualityGate
from .report_service import ReportService
from .state_machine import ensure_transition
```

   `EvidenceRepository`、`TaskRepository` 已在文件顶部从 `..storage.repositories` 导入。

4. `seed_demo_task` 开头（`bundle = build_demo_bundle()` 之前）加“已完成则跳过”，保证每次启动不重复追加快照：

```python
        existing = self.session.get(TaskTable, DEMO_TASK_ID)
        latest = ReportSnapshotRepository(self.session).get_latest(DEMO_TASK_ID)
        if (
            existing is not None
            and existing.status == TaskStatus.DONE.value
            and latest is not None
            and latest.status is ReportSnapshotStatus.CONFIRMED
            and latest.reader_ready
        ):
            return TaskCreateResponse(task_id=DEMO_TASK_ID, status=TaskStatus.DONE)
```

   （`TaskTable.status` 可能存成字符串或枚举，先看 `storage/tables.py`，按实际类型比较。）

5. 给 `seed_demo_task` 加参数 `confirm: bool = True`。在 `generate_for_workflow(...)` 之后、`return` 之前调用新方法，并改返回值：

```python
        self._complete_demo_reader_report()
        if not confirm:
            return TaskCreateResponse(task_id=DEMO_TASK_ID, status=TaskStatus.REVIEW_REQUIRED)
        new_status = ReportService(self.session).confirm_report(DEMO_TASK_ID)
        return TaskCreateResponse(task_id=DEMO_TASK_ID, status=new_status)
```

6. 新方法（照抄，已验证可通过质量门）：

```python
    def _complete_demo_reader_report(self) -> None:
        """用固定文本生成 reader_ready 快照并通过确定性质量门，任务推进到 REVIEW_REQUIRED。"""
        snapshot_repo = ReportSnapshotRepository(self.session)
        draft = snapshot_repo.get_latest(DEMO_TASK_ID)
        if draft is None:
            raise RuntimeError("demo seed: generate_for_workflow 没有生成快照")
        artifact_repo = ResearchArtifactRepository(self.session)
        artifacts = {
            ref.artifact_type: artifact_repo.get_version(DEMO_TASK_ID, ref.artifact_type, ref.version)
            for ref in draft.artifact_references
        }
        anchor_claim = next(
            claim for artifact in artifacts.values() for claim in artifact.claims if claim.evidence_ids
        )
        snapshot = ReaderReadyReportRenderer().render(
            task_id=DEMO_TASK_ID,
            template="method_selection",
            artifacts=artifacts,
            outline=build_demo_outline(),
            drafts=build_demo_drafts(anchor_claim.id, list(anchor_claim.evidence_ids)),
            conclusion_status=ReportConclusionStatus.CONDITIONAL,
            section_evidence_counts={key: 1 for key in CANONICAL_SECTION_KEYS},
            generation_provenance=ReportSnapshotProvenance(
                renderer_name="demo-fixture",
                renderer_version="1",
                source_fingerprint="sha256:demo",
                generation_reason="workflow",
            ),
        )
        evaluation = ReportQualityGate("deterministic-v1").evaluate(
            task_id=DEMO_TASK_ID,
            snapshot_id=snapshot.id,
            artifacts=artifacts,
            evidence_items=EvidenceRepository(self.session).list_by_task(DEMO_TASK_ID),
            snapshot=snapshot,
            output_language="zh",
        )
        if evaluation.is_blocked or not evaluation.deterministic_gate_passed:
            raise RuntimeError(f"demo seed: 质量门未通过 {evaluation.blocking_issue_codes}")
        snapshot = snapshot.model_copy(update={"quality_evaluation_id": evaluation.id})
        snapshot_repo.create_next(snapshot)
        ReportQualityEvaluationRepository(self.session).add(evaluation)
        self.session.commit()

        task_repo = TaskRepository(self.session)
        current = task_repo.get(DEMO_TASK_ID).status
        if current is not TaskStatus.REVIEW_REQUIRED:
            ensure_transition(current, TaskStatus.REVIEW_REQUIRED)
            task_repo.update_status(DEMO_TASK_ID, TaskStatus.REVIEW_REQUIRED)
        self.session.commit()
```

   如果某个函数签名和上面不一致（例如参数名），以代码为准做最小调整，不要改被调用方。

## 5. 不要改动

- `ReportService.confirm_report`、质量门、渲染器、状态机、仓储层（只调用，不修改）。
- `generate_for_workflow` 调用与 `allow_legacy_reader_fallback=True`。
- `POST /api/demo/seed` 的对外参数（`confirm` 只是 Python 方法参数，路由仍用默认值 `True`）。
- 现有 Demo 证据、仓库卡片等数据内容。
- 不调用任何模型（Demo 必须离线可用）。不追求报告文字质量。

## 6. 测试

在 `apps/api/mo_api/tests/integration/test_demo_fixtures.py`：

1. 更新 `test_seed_demo_offline_readable`：状态断言保持 `DONE`；`len(versions.json()) == 1` 改为 `>= 2`；`quality` 的 `snapshot_id` 应等于状态为 `confirmed` 的那个版本的 `id`（不要依赖列表顺序）。
2. 新增：

```python
@pytest.mark.asyncio
async def test_demo_done_has_confirmed_reader_ready_snapshot(client, engine) -> None:
    with Session(engine) as session:
        await DemoService(session).seed_demo_task()
    task = (await client.get(f"/api/tasks/{DEMO_TASK_ID}")).json()
    assert task["status"] == "DONE"
    versions = (await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")).json()
    latest = max(versions, key=lambda item: item["version"])
    assert latest["status"] == "confirmed"
    detail = (await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions/{latest['version']}")).json()
    assert detail["reader_ready"] is True


@pytest.mark.asyncio
async def test_demo_seed_twice_does_not_add_snapshots(client, engine) -> None:
    with Session(engine) as session:
        await DemoService(session).seed_demo_task()
    first = (await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")).json()
    with Session(engine) as session:
        await DemoService(session).seed_demo_task()
    second = (await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")).json()
    assert len(second) == len(first)
    assert (await client.get(f"/api/tasks/{DEMO_TASK_ID}")).json()["status"] == "DONE"


@pytest.mark.asyncio
async def test_demo_confirm_report_endpoint(client, engine) -> None:
    with Session(engine) as session:
        resp = await DemoService(session).seed_demo_task(confirm=False)
        assert resp.status is TaskStatus.REVIEW_REQUIRED
    r = await client.post(f"/api/tasks/{DEMO_TASK_ID}/confirm-report")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "DONE"
```

   （先看 `ReportSnapshotSummary` 和单版本接口的字段名，`status`、`version`、`reader_ready` 不一致时按实际字段改。）

运行：

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_demo_fixtures.py
```

再跑全量后端离线回归（`apps/api/.venv/bin/python -m pytest -q -m "not live_model" -p no:cacheprovider`）、前端 `npm run test:unit`。

## 7. 验收清单

- [ ] 种子后 `GET /api/tasks/demo_mo_task_001` 为 `DONE`，最新版本 `confirmed` 且 `reader_ready=True`。
- [ ] 连续种子两次，版本数不增加。
- [ ] `seed_demo_task(confirm=False)` 后，`POST /api/tasks/{id}/confirm-report` 返回 200 和 `DONE`。
- [ ] 没有调用任何模型；全量离线回归通过。
- [ ] 产品决定（轻量方案 A）已记录在 `MO_Process.md`。

## 8. 回滚

回退提交即可。注意：已运行过新代码的本地库里会多出 confirmed 快照；回退后旧种子把任务行写回 `DONE`，这些快照不影响使用。需要干净状态时删除本地 Demo 库重新启动。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-07（产品已确认轻量方案 A）：Demo 任务现在是 DONE，但唯一的报告快照是 draft。改为：种子用固定文本生成 reader_ready 快照、通过确定性质量门、调用现有 confirm_report，最终任务 DONE 且最新快照 confirmed。不调用任何模型，不追求文字质量。

严格按 docs/maintenance/refactor-tasks/P0-07-demo-status-consistency.md 第 4 节执行，代码可以照抄：
1. 新建 apps/api/mo_api/demo/fixtures/demo_reader_report.py（build_demo_outline、build_demo_drafts），并在 fixtures/__init__.py 导出。
2. demo_task_data.py 第 359 行附近任务状态改为 TaskStatus.REPORT_DRAFT.value（DONE→REPORT_DRAFT 是非法转换，所以不能保留 DONE）。
3. demo_service.py：开头加“任务已 DONE 且最新快照 confirmed 且 reader_ready 就直接返回”；seed_demo_task 新增参数 confirm: bool = True；generate_for_workflow 之后调用新方法 _complete_demo_reader_report()；confirm 为 True 时调用 ReportService(self.session).confirm_report(DEMO_TASK_ID) 并返回其状态，否则返回 REVIEW_REQUIRED。
4. 只调用 ReportService、ReportQualityGate、ReaderReadyReportRenderer、仓储和状态机，不修改它们。签名不一致时以代码为准做最小调整。
5. 更新 apps/api/mo_api/tests/integration/test_demo_fixtures.py：版本数断言改为 >= 2，quality 的 snapshot_id 对应 confirmed 版本；新增第 6 节的三个测试（DONE⇒confirmed+reader_ready、种子两次版本数不变、confirm=False 后调 confirm-report 接口得到 DONE）。
6. 运行 apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_demo_fixtures.py，再跑全量后端离线测试（-m "not live_model"）与前端 npm run test:unit。
7. 在 docs/context/MO_Process.md 追加完成记录（写明“产品决定：轻量方案 A”）。不要 push。
```
