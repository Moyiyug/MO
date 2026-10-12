# Hybrid "slot report" design: the server decides the content skeleton, the LLM only verbalizes slots (2026-10-12)

Status: P0–P3 implemented on 2026-10-12 (task doc `refactor-tasks/P1-27-hybrid-slot-report.md`); P4 paid validation awaits approval. Default flow is still write_first. Base: `refactor/p1` + PR #7 (`refactor/p1-write-first`, cce8504).
Owner priorities: (1) final report quality (readable, fast to learn from, no boilerplate or repetition, no hallucination, real numbers in the table); (2) most product features keep working.

## 0. Core idea

| Who | Decides |
|---|---|
| Code (deterministic) | Which evidence goes into which chapter, which claims are made (slots), every number/unit/condition, table cells, decision rules, conclusion status, chapter structure, and which chapter "owns" each fact |
| LLM (JSON mode) | Turning a chapter's slots into a natural paragraph: word order, connectives, intuitive explanations, examples. Each sentence must declare the `slot_ids` it covers. No new numbers or entities |
| Verification | Code checks numbers and entities against slots (free). Teaching sentences (`kind=explain`) get one batched stance call |
| On failure | Only the failing sentence is replaced by a slot's template sentence. Never rewrite the chapter, never loop |

Difference from PR #7: PR #7 writes first and checks afterwards, so the LLM decides what to say. Here the content is fixed before writing, so the LLM only decides how to say it. Reference basis: Puduppully 1809.00582 (content planning), Attribute First 2403.17104, FActScore 2305.14251, MiniCheck 2404.10774, XGrammar 2411.15100 / DeepSeek JSON mode.

## 1. Existing features that touch report generation: kept / changed / new

Code locations are in `apps/api/mo_api/` and `apps/web/src/`.

| Feature | Current code | Under slot flow | Risk |
|---|---|---|---|
| Outline | `reader_report_outline.py`, `_outline()`, prompts `outline*.md` | **Kept** (cached). Chapter plans become slot-builder input (learning_objectives, core_terms) | Low |
| Evidence packets | `reader_report_evidence.py`, `SectionEvidencePacket` (evidence / support / contradiction / gap relationships, `allowed_numeric_observations`, `forbidden_claims`) | **Kept**; this is the slot raw material | Low |
| Section write | legacy `_write_sections` / write-first `section_write_cited` | **New** stage `section_verbalize` (JSON). Legacy and write_first keep their code paths | Medium: prompt quality determines readability |
| Ledger / claim extraction | `evidence_ledger.py` `extract_claims`, `_compute_ledger` | **Changed**: claims come straight from slots (claim_id = slot_id); free sentences still go through extract_claims | Medium: the ledger repository schema stays the same, only the source changes |
| Stance judgment | `claim_stance.py`, `_judge_claim_stance` | **Kept**, but only for `explain` sentences and sentences whose number check is inconclusive. One batched call | Low |
| Critical gate / rewrite | `critical_claim_rewrite.py`, `is_critical` | **Changed**: critical claims fall back to templates by slot. The rewrite LLM call is not used | Low |
| Publication level / gap ratio | `evidence_gate.py` `decide_publication`, `gap_ratio_for` (D6 caps), `write_first.decide` | **Kept** with the same inputs (support rate + gap ratio). Gap = slot status `gap` | Low |
| Method comparison table | `method_comparison_prefill/fill/render/ledger.py`, `numbers_attributed` | **Changed**: cells are filled from `allowed_numeric_observations` plus an optional targeted benchmark fetch. The LLM only translates/abbreviates cells. Rows without stated conditions are excluded from the table | Medium |
| Quick-read | `write_first.quick_read` | **Changed** to be generated from the top-3 slots + conclusion status + decision rules, with no LLM | Low |
| Decision guide (decision_path chapter) | Was written freely by the LLM | **New** rule engine (see §6) | Medium: rules must be general across templates |
| Cross-chapter dedupe | `report_dedupe.py` (character n-gram 0.8) + `write_first.dedupe_docs` | **Changed**: slot ownership is primary (one fact belongs to one chapter). n-gram dedupe stays as a backstop | Low |
| Export | `POST /export` returns Markdown only (`markdown_with_gap_markers`); **there is no PDF** | **Kept**. Gap markers come from slot status | Low |
| Frontend article / gap display | `features/report/components/ReportArticle.tsx`, `QualityGatePanel.tsx`, `ReportEvidenceLink.tsx` | **Kept**. Optional small change: show a "teaching explanation" style for `explain` sentences | Low |
| Per-section regenerate | `POST /sections/{key}/regenerate` → `_generate_for_operation`. **In PR #7, a target_section still goes through legacy** | **Changed**: in slot mode, regenerate re-verbalizes only that chapter's slots (1–2 calls) | Medium: must keep the API contract unchanged |
| Confirm report | `POST /confirm-report`, `ReportConfirmBar.tsx` | **Kept** | Low |
| Regeneration plan / approve | `report_regeneration_plan.py`, `report_v3_regeneration.py` | **Kept**. The plan estimates calls by chapter, using the slot-mode estimate | Low–medium |
| SSE progress | `report_progress.py` `_STAGE_PHASE` / `_SECTION_STAGE_RANGES`. **Note: PR #7's `section_write_cited` and stance stages are not in this mapping, so progress falls back to the default** | **Changed**: register `slot_build`, `section_verbalize`, `slot_verify`, `table_build`; also add the write_first stages that are missing today | Low |
| Recovery / approve_retry | `report_recovery_service.py`, `report_generation_failure.py` | **Kept**. On stage failure, the slot flow falls back to all-template text instead of failing the task | Low |
| Demo seed | `routers/demo.py`, `demo/fixtures/demo_reader_report.py` | **Kept** (static snapshot). Optionally add a slot-flavored version | Low |
| API / OpenAPI | `ReportSnapshot` (`models/report_v3.py`) already has `usage_summary` | **Changed, additive only**: an optional `slot_trace` field in provenance. All existing fields are retained | Low |
| Budget / cap | `report_budget.py`, `REPORT_WRITE_FIRST_MAX_CALLS` | **Changed**: new `REPORT_SLOT_MAX_CALLS` (default 14), reusing the PR #7 cap mechanism | Low |
| Tests | 60+ unit / 15 integration report tests, including `test_write_first*.py` | **New** slot tests; old tests unchanged (each flow keeps its own) | See §11 |

## 2. Slot schema

```python
class ReportSlot(BaseModel):
    slot_id: str                 # "S-method_comparison-03", stable hash of (section, kind, evidence_ids, value)
    section_key: CanonicalSectionKey   # owner chapter (one fact, one owner)
    kind: Literal["fact", "number", "comparison", "contradiction", "gap", "definition", "explain", "decision"]
    subject: str                 # entity, e.g. "HNSW"
    predicate: str               # short canonical claim, e.g. "recall@10 under setting X"
    value: str | None = None     # "0.95"
    unit: str | None = None
    conditions: dict[str, str] = {}   # dataset / hardware / version; missing keys are explicit
    evidence_ids: list[str]      # required unless kind in {explain, decision}
    strength: Literal["shown", "reported", "suggested", "unknown"]  # caps verb strength
    critical: bool               # mirrors evidence_ledger.is_critical
    template: str                # deterministic fallback sentence, always valid
    must_include: list[str]      # tokens the sentence must contain (numbers, entity names)
    references_slots: list[str] = []  # in other chapters: may be referenced in one clause, not re-stated
```

## 3. Building slots per chapter (code, zero calls)

Shared steps: the packet's `allowed_numeric_observations` become `number` slots; `support_relationships` become `fact`; `contradiction_relationships` become `contradiction`; `gap_relationships` become `gap`; `forbidden_claims` go on a blocklist. Rank by evidence quality and coverage of the outline's learning_objectives. At most 6–8 slots per chapter. A fact is assigned to the highest-priority chapter by the ownership table below; other chapters may only reference it through `references_slots`.

| Chapter | Slot sources | Notes |
|---|---|---|
| conclusion | top-3 claims + conclusion status (§7) | Restates nothing; it references other chapters' slots |
| problem_framing | outline central_question, core_terms → `definition` | Little numeric evidence: mainly `explain` |
| research_landscape | fact / comparison per source | |
| method_comparison | number + comparison; table (§5) | Only chapter that owns numbers |
| gaps_and_contradictions | contradiction + gap | |
| experiment_plan | gaps → "what to measure" `explain` + decision | |
| decision_path | rule engine output `decision` (§6) | |
| limitations_and_references | **fully deterministic template**: gap list + source list. No LLM, no stance | Fixes the PR #7 problem where limitation sentences were marked （待核实） |

**Teaching / explanation chapters (avoiding stiffness):** these chapters contain few facts, so the code generates "teaching intent" slots of `kind=explain`. Each carries a learning objective, the term to explain, an optional anchor fact slot, and an allowed form: analogy, small example, or common misconception. The LLM writes these freely, but they (a) may not contain numbers or entity names outside `must_include` and the term list, and (b) are labeled [T] (teaching) in the ledger: the batched stance call only checks that they "do not contradict evidence". Each chapter has at most 2 explain slots, and each slot has a unique angle (analogy / example / misconception, rotated per chapter), so the same paraphrase cannot appear in several chapters.

## 4. LLM verbalization (JSON mode, one call per chapter)

Input: the chapter's slot list (no raw evidence full text; only quote_or_summary snippets for `explain`), the reader level, and the ids of slots already "owned" by previous chapters.
Output schema:
```json
{"lead": {"text": "...", "slot_ids": ["S-..."]},
 "paragraphs": [{"sentences": [{"text": "...", "slot_ids": ["S-..-01"], "kind": "fact|explain|transition"}]}]}
```
Rules: every non-explain slot must be covered exactly once; a sentence may combine 1–2 slots (keeps prose natural); `transition` sentences may not contain numbers or entities; the writing is in Chinese and verb strength may not exceed `strength`.
Server validation (pure code):
1. JSON parsed with pydantic. If it fails: one cheap retry with the error message, then template fallback for the whole chapter.
2. Every number in a sentence (`_BARE_NUMBER` regex, reusing method_comparison_fill) must be in that sentence's slots' value/conditions. Every entity name must be in the slots' subject / must_include or the outline's core_terms.
3. Coverage: an uncovered slot gets its template sentence inserted at the end of the paragraph.
4. A sentence failing check 2: replaced by the template sentence of its first slot (a transition sentence is just dropped).
The result is mapped onto the existing `NarrativeSectionDraft` (lead / paragraphs / sentence_annotations), so the renderer, ledger repository and frontend stay unchanged.

## 5. Table building

1. Rows = methods from the outline/prefill (`method_comparison_prefill`). Columns = metrics present in ≥2 rows' numeric observations.
2. Cells come only from `allowed_numeric_observations` (value + unit + conditions + evidence_id). Comparability rule: values in one column are compared only when their conditions (dataset/hardware/k) are equal; otherwise a footnote says "条件不同，不可直接比较" ("conditions differ, not directly comparable").
3. Missing cells: optional **targeted benchmark fetch** (config `REPORT_SLOT_BENCHMARK_FETCH`, default off): for known domains, query ann-benchmarks result pages / the Semantic Scholar API by method name. The result is stored as a new evidence item with its source URL. It is free (no LLM), with a network timeout and cache. If nothing is found, the cell is left empty and shown as "无可比数据" ("no comparable data"), never "未说明" ("not stated").
4. A row with fewer than 2 filled cells is dropped from the table and listed in the gaps chapter.
5. LLM: only `method_comparison_translate` (an existing prompt) for English cells, optional.

## 6. Decision guide rules (code)

Template-specific rule table (`decision_rules.py`), with inputs from table cells + slot statuses, e.g.:
- If method A is better than B on metric M under identical conditions by ≥X% (configurable) → "若重视 M，优先 A（依据 [E..]）" ("if M matters, prefer A (basis [E..])").
- If contradiction slots exist for A → "A 的结论存在冲突，先做实验计划中的第 n 步" ("A's conclusion is contested; first do step n of the experiment plan").
- If gap ratio > threshold → "证据不足以选型，建议先补充 …" ("evidence is insufficient for a choice; first add …").
Output: `decision` slots. The LLM verbalizes them but may not change their condition/result.

## 7. Conclusion status computation

`status = f(support_rate of critical slots, contradiction count, gap ratio)`:
- ≥80% critical slots supported, no unresolved contradiction → "证据支持" ("supported by evidence")
- ≥50% or conditional (strength=suggested present) → "有条件支持" ("conditionally supported"). **This fixes the "证据支持 + conditional wording" conflict.**
- otherwise → "证据不足" ("insufficient evidence")
The conclusion chapter's verb strength is capped by the status (prompt + validation word list).

## 8. Dedupe by slot ownership

Each fact slot has exactly one owner chapter (§3 table). Other chapters receive only references (a "see chapter X" clause allowed by validation). The n-gram dedupe in `report_dedupe` stays as a backstop for the LLM's transition/explain sentences. A new check finds explain sentences across chapters with high semantic overlap (character 3-gram Jaccard > 0.6) and drops the later one.

## 9. Per-sentence verification and error localization

Each sentence records: slot_ids, check results (numbers / entities / coverage), stance verdict (for explain only), and its final source (`llm` | `template`). The result goes into `provenance.slot_trace`. A failure only replaces that sentence; the quality panel can show "N 句已回退为模板句" ("N sentences fell back to template sentences").

## 10. Cost and cap

Calls: 8 chapters minus 1 (limitations is a pure template) = 7 verbalize calls + 1 batched stance + 0–2 JSON retries + 0–1 table translation; outline/packets are cached from the existing flow. **Typically 9–11 calls, cap 14** (`REPORT_SLOT_MAX_CALLS`). Tokens: input is lighter than PR #7 (slots instead of full evidence), about 25–35k prompt / 5–7k completion → **about 0.10–0.15 yuan per report** (DeepSeek peak price 2 yuan per M input / 8 yuan per M output). When the cap is reached, the remaining chapters use templates directly; the report is still produced.

## 11. Config and coexistence

`report_flow: Literal["slot", "write_first", "legacy"]`. Default stays `write_first` until Phase 4 is accepted; then switch to `slot`. The three flows are fully independent, selected in `_generate_for_operation`. A snapshot records `provenance.report_flow`, so a regenerate uses the same flow as the original snapshot.
Migration: **no DB migration needed** (slot_trace is stored in existing provenance JSON; the ledger uses the existing table). Old snapshots remain readable.

## 12. Frontend changes

Required: none (the data shape is unchanged). Recommended (small): (1) QualityGatePanel shows the template-fallback count; (2) explain sentences get a light "讲解" ("explanation") style; (3) the table shows a "条件不同" ("conditions differ") footnote. About 0.5 day.

## 13. Test strategy (offline, no paid calls)

- Unit tests: slot builder (each chapter, ownership uniqueness), validator (numbers / entities / coverage), templates, rule engine, conclusion status, table comparability.
- Offline replay: a FakeGateway returns recorded / hand-written JSON (including bad JSON, extra numbers, missing slots) and runs the whole pipeline on the t11 inputs (cached outline/packets in `/tmp/mo-live/mo.pre-v2.db`, not committed) → asserts: zero numbers not present in evidence, zero cross-chapter duplicate facts, no "未说明" table cells, conclusion status consistent with the wording, call count ≤ cap.
- Contracts: OpenAPI snapshot unchanged except the additive field; existing report tests all pass under `report_flow=write_first/legacy`.
- Golden report: a stored Markdown snapshot of the offline replay for manual review.

## 14. Phases and checkpoints

| Phase | Content | Effort | Checkpoint |
|---|---|---|---|
| P0 | Slot model + builder + templates; an "all-template" report runs end to end (0 calls) | 1 day | All-template report readable and accurate (reviewed by owner) |
| P1 | Verbalize prompt + JSON validation + fallback; FakeGateway replay | 1–1.5 days | Offline replay passes the §13 assertions |
| P2 | Table rebuild + decision rules + conclusion status + quick-read | 1 day | t11 table has no "未说明"; status consistent |
| P3 | Section regenerate, progress stages, slot_trace, frontend small changes, docs | 0.5–1 day | All existing tests + CI green |
| P4 | **One** paid real validation (needs owner approval) | 0.5 day | Owner reviews the report; then decide on switching the default |
Total about 4–5 days (more than the earlier 2–3-day estimate, because regenerate / progress / table / rules are now in scope).

## 15. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Template sentences read stiff | Templates are a backstop only; the target fallback rate is <15%. Explain slots give the LLM room. Each fallback is shown in the quality panel |
| Explain sentences still contain unsupported content | No new numbers/entities allowed + batched stance check + counted as [T], not facts |
| Teaching chapters become thin | Outline learning_objectives guarantee ≥1 explain slot per objective |
| Table emptier than before | That is honest; rows without data move to the gaps chapter; optional benchmark fetch |
| Rule engine is too narrow for other templates | Rules are keyed by template; a template without rules gets a generic "evidence status" decision |
| Entity-check false positives (Chinese/English aliases) | Reuse `_method_aliases`; unknown entities only trigger fallback, never failure |
| Three flows increase maintenance | After P4 is accepted, plan to delete legacy (separate decision) |

## P4 真实运行记录（2026-10-12，t11 研究复用）

| 运行 | 调用 | tokens（入/出） | 费用 | 结果 |
|---|---|---|---|---|
| r1 | 8 | 20265 / 2572 | ≈0.061 元 | 模型多数逐字照抄模板；英文原文直接引用；选型/结论句被核查打回；第五章 JSON 外壳不合规 |
| r2 | 8 | 22525 / 3182 | ≈0.071 元 | 最佳：自然度明显改善，模板兜底约 13%（不含本来就由代码写的列表/第八章）|
| r3 | 8 | 19873 / 3287 | ≈0.066 元 | 第七章 JSON 外壳不合规，整章兜底，较 r2 差 |

r1→r2 改动：提示词要求改写而不是照抄、合并相关槽位、每段补一句“对读者意味着什么”、英文摘录用中文转述；英文摘录不再原样进模板；选型规则/结论摘要句由规则判定而不送证据核查；JSON 宽松解析。
r2→r3 之后改动（未再付费验证）：速读要点按测量值去重、推断分排后；未被转述的英文摘录不打印；兼容更多 JSON 外形。
建议：暂不切默认，先修 JSON 外壳失败率后再做一次付费验证。

## P5 结构化输出加固 + 复验（2026-10-12）

- 第 1 层：章节改写与批量核查改用 DeepSeek beta 严格工具调用（`strict: true`，base_url `/beta`，强制 tool_choice），schema 扁平、全字段 required、`additionalProperties:false`、不用长度/条数约束（改由代码检查）。beta 拒绝（400/404）时自动退回 `json_object`。开关 `MODEL_STRICT_TOOLS`（默认开）。一次探针调用确认两个 schema 均被服务端接受（541/77 tokens）。
- 第 2 层：统一宽松解析 `json.loads → json_repair → 宽松 pydantic`，逐条保留好句、丢坏句，超量截断。
- 第 3 层：`finish_reason=length` 时保留完整条目、丢掉最后半句；被服务器打回或漏写的槽位只回炉一次（`section_verbalize_repair`，附带中文原因），仍不合格的逐句退回模板，永不整章退回；首轮整章不可用也按槽位回炉。
- 第 4 层：章节失败时记录精确校验错误（`REPORT_STRUCTURED_INVALID ... error=<字段路径: 原因>`）。
- 模型名核对：`deepseek-flash` / `deepseek-v4-pro` 与官方文档一致。
- 复验 r4（t11）：10 次调用（7 章 + 2 次回炉 + 1 次核查），约 0.10 元；0 个整章兜底，速读无重复。已将 `REPORT_FLOW` 默认切为 `slot`（write_first / legacy 仍可切回）。
