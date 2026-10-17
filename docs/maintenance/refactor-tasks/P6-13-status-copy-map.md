# P6-13 状态措辞（1/2）：内部代码 → 人话 + 下一步，集中成一张表

> 对应建议 8。前置：P6-12。规模：S（1 个提交）。**阶段 C 开始。** 只新增文案表和纯函数，不改页面。

## 1. 目标
一个集中的 `lib/statusCopy.ts`：把质量门禁的内部代码（如 `REPRODUCTION_RUN_LOG_REQUIRED`）翻成"一句人话 + 影响 + 下一步动作类型"，未知代码有安全的兜底（不显示全大写代码）。

## 2. 背景（已核对）
- 质量问题类型：`QualityIssue { code, message, blocking, artifact_type, claim_id, evidence_id }`（`types/reportV3.ts`）。
- 后端已有的代码（`rg -n '"[A-Z][A-Z_]{8,}"' apps/api/mo_api/services/research_quality.py apps/api/mo_api/services/artifact_validation.py`，目前能看到）：`ACTIONABILITY_INCOMPLETE, CLAIM_EVIDENCE_REQUIRED, CLAIM_REFERENCE_MISSING, CONCLUSION_STATUS_MISMATCH, CROSS_SOURCE_SYNTHESIS_LIMITED, DECISION_FIELD_REQUIRED, EDITOR_UNAPPROVED_CLAIM, EVIDENCE_REFERENCE_MISSING, EVIDENCE_TASK_MISMATCH, EXPERIMENT_FIELD_REQUIRED, FALSIFICATION_CRITERIA_REQUIRED, GROUNDING_CRITICAL_UNRESOLVED, INTERNAL_ID_LEAKED, MODEL_ENHANCEMENT_FAILED, MODEL_INFERENCE_LABELED_FACT, NARRATIVE_CLAIM_ANCHOR_INVALID, NARRATIVE_GENERATION_INCOMPLETE, NARRATIVE_SECTION_MISSING, NUMERIC_SOURCE_CONTEXT_MISSING, PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED, QUESTION_COVERAGE_INCOMPLETE, READING_LENGTH_HINT, REPORT_LANGUAGE_MISMATCH, REPRODUCTION_NOT_RUN, REPRODUCTION_RUN_LOG_REQUIRED, REQUIRED_ARTIFACT_MISSING, RESEARCH_OBJECT_MISMATCH, SNAPSHOT_ARTIFACT_REFERENCE_INVALID, SOURCE_QUALITY_LIMITED, STATIC_EVIDENCE_PRESENTED_AS_RUNTIME, UNCERTAINTY_HANDLING_LIMITED`。后端另有中文说明表在 `research_quality.py:41` 附近（只是参考，**前端不引用后端文件**）。**开工时先重新跑上面的 rg，以代码为准；漏了的代码走兜底。**
- 现有前端"人话"先例：`lib/ingestFailure.ts`（`INGEST_FAILURE_TEXT` + `ingestFailureText(code)`，未知返回 `null`），写法照它。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/lib/statusCopy.ts` | 新建 |
| `apps/web/src/lib/statusCopy.test.ts` | 新建 |

## 4. 步骤（提交 1）
1. `statusCopy.ts`：
```ts
export type NextStepKind = 'open_artifact' | 'open_evidence' | 'recheck' | 'view_section' | 'none'
export interface IssueCopy {
  title: string       // 一句话，≤24 字，例如“缺少复现运行记录”
  impact: string      // 对读者意味着什么，≤40 字
  next: string        // 下一步建议，≤40 字
  nextKind: NextStepKind
}
export const QUALITY_ISSUE_COPY: Record<string, IssueCopy> = { /* 见 3 */ }
export const FALLBACK_ISSUE_COPY: IssueCopy = { title: '有一项质量检查未通过', impact: '这一项会影响报告能否被确认。', next: '展开“技术详情”查看原因。', nextKind: 'none' }
export function issueCopyFor(code: string): IssueCopy
export function isRawCode(text: string): boolean          // /^[A-Z][A-Z0-9_]{5,}$/
export function readableIssueMessage(code: string, message: string): string
```
2. 表内容至少包含下列 8 条（其余代码照同样格式补齐，句子必须是中文、不含代码名）：
   - `REPRODUCTION_RUN_LOG_REQUIRED`：title `缺少复现运行记录`；impact `报告里写了"已复现"，但没有对应的运行日志可查`；next `去科研产物里补充运行日志，或把相关说法改为未复现`；nextKind `open_artifact`。
   - `REPRODUCTION_NOT_RUN`：title `本次没有实际复现`；impact `相关结论按"未复现"处理，只作参考`；next `如需验证，可在计划里开启冒烟测试后重跑`；nextKind `none`。
   - `EVIDENCE_REFERENCE_MISSING`：title `有论断找不到对应证据`；impact `这些论断暂时没有依据`；next `查看相关论断，补证据或删掉该论断`；nextKind `open_evidence`。
   - `CLAIM_EVIDENCE_REQUIRED`：title `有论断没有证据支撑`；impact 同上；next `补充证据或把它降级为"待确认"`；nextKind `open_evidence`。
   - `SOURCE_QUALITY_LIMITED`：title `来源质量有限`；impact `主要依据来自低可信度来源`；next `补充官方文档、论文或代码证据`；nextKind `open_evidence`。
   - `UNCERTAINTY_HANDLING_LIMITED`：title `对不确定性交代不够`；impact `读者可能高估结论的把握`；next `在对应章节补充适用条件和局限`；nextKind `view_section`。
   - `NARRATIVE_SECTION_MISSING`：title `有章节没有生成`；impact `报告不完整，不能确认`；next `按最新规则复检，或重新生成该章节`；nextKind `recheck`。
   - `STATIC_EVIDENCE_PRESENTED_AS_RUNTIME`：title `把静态分析当成了运行结果`；impact `读者会误以为这是实测`；next `把相关数字标注为"静态分析"`；nextKind `view_section`。
3. `issueCopyFor(code)`：命中返回表项；未命中返回 `FALLBACK_ISSUE_COPY`。`readableIssueMessage(code, message)`：`message` 为空或 `isRawCode(message)` 时返回 `issueCopyFor(code).impact`，否则原样返回 `message`。
4. `statusCopy.test.ts`：
   - 对表里**每个** key：`title/impact/next` 不含 `[A-Z_]{6,}`，长度 ≤ 60，`nextKind` 合法；
   - `issueCopyFor('NO_SUCH')` 返回兜底且不含代码名；
   - `isRawCode('REPRODUCTION_RUN_LOG_REQUIRED') === true`、`isRawCode('缺少日志') === false`、`isRawCode('Not a code') === false`；
   - `readableIssueMessage('X', 'SOME_RAW_CODE')` 返回兜底 impact；`readableIssueMessage('X', '正常句子')` 原样返回。

## 5. 不要碰
任何组件；`ingestFailure.ts`；`uiCopy.ts`；后端。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/lib/statusCopy.test.ts src/lib/ingestFailure.test.ts
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/lib/statusCopy.ts
```
（`ingestFailure.test.ts` 若不存在就只跑第一个文件。）

## 7. 验收
§6 通过；新文件只有 2 个。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-13：按 docs/maintenance/refactor-tasks/P6-13-status-copy-map.md 新增 lib/statusCopy.ts 与测试。不改任何组件。只跑 §6。提交 "P6-13: plain-language copy for quality issue codes".
```
