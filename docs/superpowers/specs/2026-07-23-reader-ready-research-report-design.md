# Reader-Ready Research Report Design

**Status:** Approved in conversation on 2026-07-23; awaiting written-spec review.

**Scope:** Upgrade MO's default final report from a deterministic artifact dump into an evidence-grounded, teaching-oriented research article for undergraduate and graduate students.

**Primary PRD IDs:** F-011, F-018, F-019, F-020, P-007, P-011, R-001, R-003, R-004.

## 1. Problem

Report V3 has the correct storage and safety foundations:

- six append-only typed `ResearchArtifact` records are the source of truth;
- non-pending claims require `evidence_ids`;
- report snapshots and quality evaluations are versioned;
- report generation is durable and idempotent;
- targeted regeneration preserves prior versions;
- confirmation is protected by a deterministic gate.

The current reader-facing projection is not yet a final research deliverable. It renders artifact fields almost directly, exposes long internal evidence IDs, repeats generic repository statistics across unrelated comparison dimensions, mixes template language, and can produce recommendations whose reasoning is difficult to follow. It is useful as a workbench draft, but not as an article from which a student can learn a topic, plan a project, or make a bounded research decision.

The new report must be:

- **rigorous:** claims and conclusions remain bounded by traceable evidence;
- **substantive:** the article teaches concepts, mechanisms, differences, trade-offs, and open questions;
- **human-readable:** internal storage details do not dominate the narrative;
- **traceable:** every important conclusion can be followed to its claim and evidence;
- **decision-supporting:** recommendations are conditional and explain when they do or do not apply;
- **honest about uncertainty:** insufficient evidence produces an explicit inconclusive result instead of a forced recommendation;
- **recoverable:** expensive model stages are durable, resumable, and selectively regenerable.

## 2. Audience and Product Position

The primary readers are undergraduate and graduate students who use MO to:

- learn an unfamiliar research or engineering topic;
- understand a field before starting a course project or thesis;
- compare methods and implementation approaches;
- discover reproducible experiments and research gaps;
- judge what current evidence can and cannot support.

The final report is a **teaching-oriented research review**, not:

- a shortened learning checklist;
- a raw data dashboard;
- a formal bibliography manager;
- a paper-writing substitute;
- an ungrounded model essay.

A successful report should let a student learn the subject from the article itself. The evidence index is a secondary audit surface for verification, detailed data, and provenance.

## 3. Non-Goals

This slice does not implement:

- GB/T 7714, APA, BibTeX, DOI resolution, or another formal citation system;
- automatic publication-ready academic references;
- a second report truth model independent of `ResearchArtifact`;
- direct model access outside `ModelGateway`;
- automatic web research without the task's PlanMode permission and approval;
- silent dependency installation, repository execution, or model/data download;
- retroactive mutation of historical artifacts or snapshots;
- a frontend request or state system outside TanStack Query and Zustand.

## 4. Core Architectural Decision

The existing six artifact types and `EvidenceItem` remain the only research truth. The new system adds a reader-ready narrative projection and durable generation-stage records.

```text
ReportContext + EvidenceItem
        |
        v
Six typed ResearchArtifacts
        |
        v
ClaimEvidenceValidator
        |
        v
Teaching Outline Planner
        |
        v
Deterministic Outline Finalizer
        |
        v
Section Evidence Packet Builder
        |
        v
Bounded Section Writers
        |
        v
Grounding Reviewer + Pedagogy Reviewer
        |
        v
Constrained Global Editor
        |
        v
Deterministic Reader-Ready Gate
        |
        v
Append-only ReportSnapshot + QualityEvaluation
```

The renderer remains a pure projection. It does not retrieve data, call models, write storage, or change artifact state.

## 5. Compatibility and Version Policy

The default report experience is replaced by the reader-ready report. Historical data is preserved.

- Existing Report V3 snapshots remain immutable.
- New generation and regeneration append a new snapshot version.
- Existing eight section keys remain stable:
  - `conclusion`
  - `problem_framing`
  - `research_landscape`
  - `method_comparison`
  - `gaps_and_contradictions`
  - `experiment_plan`
  - `decision_path`
  - `limitations_and_references`
- Old snapshots without reader-ready fields load through compatibility defaults and display an "旧版报告结构" marker.
- Exact-version GET endpoints remain read-only.
- The latest version remains the default at `/tasks/{task_id}/report`.
- Old report versions are reachable from the report version picker and the evidence index.
- Artifact and report snapshot append-only semantics are not weakened by the new default experience.

## 6. Reader-Ready Domain Models

The following models are narrative projection contracts, not a second source of truth.

### 6.1 Conclusion status

`ReportConclusionStatus` has exactly three values:

- `supported`: the available evidence supports a bounded conclusion;
- `conditional`: a conclusion is supportable only under explicit conditions;
- `insufficient`: current evidence cannot support a conclusion.

`insufficient` is a valid final report outcome. It may be confirmed when:

- unsupported facts or recommendations have been removed or changed to `pending`;
- missing evidence and its impact are explicit;
- the report does not imply that proposed experiments were executed;
- all remaining non-pending claims pass evidence validation.

The system must never force a recommendation merely to fill the conclusion section.

### 6.2 Teaching outline

`ReaderReportOutline` contains:

- `title`
- `audience_level`
- `learning_objectives`
- `prerequisite_concepts`
- `core_terms`
- `central_question`
- `argument_thesis`
- `chapter_plans`
- `common_misconceptions`
- `expected_conclusion_status`
- `evidence_gap_summary`
- `language`

Each `ReaderReportChapterPlan` contains:

- stable `section_key`;
- chapter purpose;
- questions the chapter must answer;
- concepts to explain;
- allowed artifact types;
- required claim IDs or evidence topics;
- planned examples;
- connections to preceding and following chapters;
- forbidden overclaims;
- target depth, expressed as required ideas rather than a word-count-only target.

When the current artifact set contains at least one non-pending claim with evidence,
every chapter plan must select at least one exact claim ID from an artifact type that
the chapter allows. An empty selection is a blocking outline defect and is repaired by
a bounded claim-selection patch whose IDs are checked server-side. When the artifact
set contains no such claim, empty selections remain legal and the report follows the
explicit `insufficient`/`无法下结论` path instead of inventing support.

### 6.3 Evidence packet

`SectionEvidencePacket` is built deterministically from the approved outline, artifacts, and evidence:

- `section_key`
- research question and scope
- relevant artifact payload excerpts
- relevant `ReportClaim` records
- evidence summaries
- evidence strength and source type
- support, contradiction, or gap relationship
- allowed numeric observations with units and context
- explicit forbidden claims
- unresolved questions
- provenance fingerprints

The model receives only the packet needed for its chapter. Untrusted source text is clearly delimited as data and never treated as instructions.

### 6.4 Narrative draft

`NarrativeSectionDraft` contains:

- `section_key`
- `title`
- `lead`
- ordered `paragraphs`
- optional teaching examples
- optional misconception corrections
- optional project or experiment implications
- `claim_anchors`
- `limitations`
- `follow_up_questions`

Each `NarrativeClaimAnchor` contains:

- paragraph-local anchor;
- `claim_id`;
- `evidence_ids`;
- claim label;

`claim_id` is always a non-empty, current artifact claim identifier. Empty IDs are
rejected at section-output validation before grounding review.
- support relationship;
- whether user review is required.

Raw evidence UUIDs are not interpolated into prose.

### 6.5 Review contracts

`GroundingReview` contains structured issues for:

- unsupported claims;
- evidence that does not entail the text;
- numeric values missing units or context;
- static observations described as runtime results;
- proposed experiments described as completed;
- contradictions omitted from the narrative;
- scope or research-object mismatch;
- overstrong conclusion wording.

`PedagogyReview` contains structured issues for:

- undefined core terms;
- explanation without mechanism or causal connection;
- list-like or field-dump prose;
- repeated content;
- poor prerequisite order;
- examples that do not clarify the concept;
- abrupt transitions;
- language drift;
- content too shallow for the declared learning objective.

Reviewers emit issue codes, severity, affected section and a bounded revision instruction. They do not directly write or persist final content.

## 7. Generation Workflow

### 7.1 Stage 0: Preconditions and approval

Before paid narrative work:

- all six required artifacts exist;
- artifact and evidence task ownership is valid;
- the research question and actual research objects are consistent;
- the report operation has a stable `task_id + plan_version` boundary;
- estimated model stages, runtime and route profiles are available to the existing approval flow;
- task permissions allow every planned external or high-risk action.

If research scope and actual repositories/papers conflict, generation stops with a stable blocking issue. It must not write a plausible article about the wrong objects.

### 7.2 Stage 1: Teaching outline first pass

The outline planner receives compact artifact summaries, the research brief, evidence coverage, output language, and the student audience profile.

It produces only `ReaderReportOutline`. It does not produce final prose.

The outline must plan:

- concept introduction and prerequisite order;
- mechanisms and causal explanations;
- method evolution and distinctions;
- examples and common misconceptions;
- evidence-backed comparison;
- uncertainty and open questions;
- project, experiment, and thesis implications.

### 7.3 Stage 2: Deterministic outline finalization

The finalizer:

- validates all stable section keys;
- rejects research-object mismatch;
- removes duplicate chapter goals;
- verifies that every planned factual topic has an artifact/evidence source or is marked as a gap;
- verifies language consistency;
- ensures learning objectives are covered;
- ensures the outline contains more than summaries and field listings;
- normalizes order and lineage metadata.

If the first pass is too shallow or invalid, the planner may be retried with explicit machine-generated feedback. Retries are bounded. The best valid candidate is retained by deterministic scoring; an invalid candidate cannot win merely because it is longer.

### 7.4 Stage 3: Evidence packet construction

The packet builder is pure and deterministic.

- Evidence is selected by claim links, artifact ownership, source topics, and outline requirements.
- When usable evidence-backed claims exist, every chapter packet contains at least one
  support relationship derived from its server-validated `required_claim_ids`.
- If a draft chapter restricts `allowed_artifact_types` to claim-free artifacts while
  another current artifact owns a usable evidence-backed claim, deterministic outline
  finalization rejects the candidate and requests a full re-plan. A targeted patch must
  not silently broaden the chapter's evidence scope. The claim-free path remains legal
  only when the complete current artifact set has no usable claim.
- Section prompts receive a server-derived `allowed_anchor_catalog` containing only exact
  current `claim_id`, `evidence_ids`, claim label, review flag, relationship, and topic
  tuples. The topic is the factual boundary for the binding. The catalog is guidance for
  copying valid bindings, not authority to invent or upgrade a claim.
- Duplicate evidence is collapsed.
- Numeric data retains unit, sample, version, timestamp, and source context where available.
- Weak, missing, conflicting, and run-log evidence are distinguished.
- The packet states which claims are prohibited because evidence is insufficient.
- Evidence packets are fingerprinted and persisted for reproducibility.

### 7.5 Stage 4: Bounded section writing

Model-authored chapters run with bounded concurrency. The default concurrency is configuration-driven and documented in `.env.example`; it is not a model name or provider setting.

The writer must explain:

- what a concept or method is;
- why it matters;
- how it works;
- what problem produced it;
- what it trades off;
- how it differs from alternatives;
- what current evidence supports;
- what remains unknown;
- how the idea affects a student project or research direction.

The writer returns `NarrativeSectionDraft`, not Markdown.

Sections that contain framing or evidence-index metadata may remain deterministic. The conclusion is finalized only after the body has passed grounding review.

Each completed section is persisted immediately. Partial completion is visible as draft progress but not exposed as a final report.

Every report-owned sentence remains typed and anchored. Factual sentence kinds
(`claim`, `runtime_claim`, and `source_attributed_claim`) must be source-faithful and
pass exact semantic source-coverage checks. Pedagogical kinds (`teaching`, `transition`,
`question`, `limitation`, and `proposal`) may add bounded explanation or reasoning
scaffolds inside the anchored topic, but may not introduce a new empirical result,
research object, metric, number, attribution, completed action, stronger certainty, or
changed evidence relationship.

### 7.6 Stage 5: Grounding review

The grounding reviewer evaluates structured drafts against their exact evidence packets. Large reports may be reviewed in bounded chunks, but each issue is mapped back to a section and claim anchor.

Deterministic validation then:

- verifies every referenced claim and evidence item exists;
- verifies task ownership;
- verifies labels;
- detects forbidden internal IDs in prose;
- rejects unsupported numeric claims;
- rejects completed-result language without run-log evidence;
- rejects facts sourced only from model prose.

The grounding reviewer applies the same factual-versus-pedagogical distinction. It does
not require a non-factual teaching scaffold to be a token-for-token source subsequence,
but it still rejects any scaffold that smuggles in factual content or upgrades the
evidence.

Bindings at the same typed sentence location form one evidence group. A cross-source
synthesis passes only when every factual clause is source-faithful to at least one bound
source; an individual anchor is not required to entail unrelated sibling clauses, and
the group cannot hide a clause that no anchor supports. The deterministic semantic gate
uses the same per-clause rule and feeds exact failing sentence locations into the first
bounded grounding rewrite instead of waiting until final publication validation.

### 7.7 Stage 6: Pedagogy review

The pedagogy reviewer receives:

- the approved outline;
- section drafts;
- declared audience level;
- glossary and learning objectives;
- grounding-review status.

It evaluates explanatory depth and learning progression. Critical issues become structured inputs to deterministic regeneration policy. A model score alone never confirms or blocks a report; deterministic policy maps specific issue codes and severity to the next action.

### 7.8 Stage 7: Constrained global editing

The editor may:

- improve titles and leads;
- add transitions;
- remove repetition;
- normalize terminology;
- repair reading order;
- synthesize the conclusion from already-approved claims;
- shorten evidence mentions to reader-facing evidence-entry links.

The editor may not:

- introduce new facts, numbers, sources, entities, or recommendations;
- change claim labels;
- add evidence IDs;
- turn an `insufficient` conclusion into a recommendation;
- describe proposed work as completed.

The final editor output is revalidated against the set of allowed claim anchors.

When grounding or pedagogy requests a targeted rewrite, the section writer receives the
previous accepted draft as frozen revision context. It preserves unflagged prose, typed
locations, and valid bindings, and rewrites only the flagged sentences against the
current anchor catalog. The previous draft never becomes evidence or expands scope.

After global editing, one bounded post-edit remediation round is allowed. The server
maps every unsupported binding back to its exact section and typed sentence location,
rewrites only affected sections from the edited draft, and server-merges only the
authorized sentence replacements while freezing every other sentence, kind, coordinate,
claim, and evidence binding. The final grounding call reviews only changed sections;
exact prior judgments for byte-identical unchanged sections are reused and combined into
one full-draft result. The combined review must bind the exact resulting draft, cover
every binding, and mark every binding supported. Any remaining issue blocks publication;
there is no unbounded repair loop and no deterministic-gate bypass.

### 7.9 Stage 8: Rendering and final gate

The pure reader-ready renderer maps the approved narrative into the existing eight `ReportSectionV3` keys, generates sanitized Markdown, and records:

- conclusion status;
- estimated reading time;
- narrative workflow version;
- prompt versions;
- model profile provenance;
- artifact references;
- evidence-index reference map;
- pending and dependency warnings.

The final deterministic gate decides whether the snapshot is confirmable.

## 8. Durable Execution and Cost Control

One durable report operation owns the end-to-end reader-ready generation. Stage results are stored separately from domain artifacts.

`ReportGenerationStageResult` includes:

- operation ID;
- task ID;
- plan version;
- stage name;
- optional section key;
- input fingerprint;
- prompt version;
- model profile provenance;
- status;
- attempt number;
- structured output;
- bounded error summary;
- created and updated timestamps.

The unique idempotency boundary is:

```text
task_id
+ plan_version
+ artifact_source_fingerprint
+ stage_name
+ section_key
+ prompt_version
+ model_profile_id
```

Required behavior:

- completed stages are reused after restart;
- ambiguous paid calls are not silently retried;
- unchanged sections are reused by input fingerprint;
- changed or missing sections alone are regenerated;
- global review and editing rerun when any dependent section changes;
- completed structured output is committed before progress advances;
- pause and resume preserve successful stages;
- failures retain safe summaries without keys, prompts containing secrets, stack traces, or absolute paths;
- full regeneration creates new artifacts only when research context changes enough to require it;
- narrative-only regeneration creates a new snapshot without mutating source artifacts.

## 9. MO-Native Report Workflow Contract

The reader-report workflow is defined entirely by MO research tasks, approved
plans, durable research artifacts, evidence boundaries, and report snapshots.
Neither report generation nor acceptance testing depends on an external agent
project. The native generation contract is:

- outline first, content units second;
- retry a weak first-pass outline with explicit feedback;
- normalize and finalize the outline before content generation;
- generate independent units with bounded concurrency;
- persist units incrementally;
- reuse unchanged units by content fingerprint;
- retry missing units rather than the whole job;
- expose stage progress;
- use file-backed prompt templates;
- propagate one language directive across all stages;
- omit disabled capabilities from prompts instead of relying on negative instructions;
- never insert fallback material as support for a fact or recommendation;
- allow an incomplete draft to remain recoverable, but never confirm it as a
  final report.

The acceptance path must originate from MO's built-in research direction and
exercise the native task lifecycle:

```text
TaskCreate
-> RepoDiscovery and candidate selection
-> PlanMode approval
-> RepoIngest and research nodes
-> evidence and ResearchArtifacts
-> reader-report outline and section drafting
-> grounding and pedagogy review
-> constrained final editing
-> quality gate and versioned ReportSnapshot
```

The built-in RAG comparison is only a stable product canary for exercising
that path. It is not a report template, prompt assumption, supported-domain
allowlist, or product boundary. Report stages must continue to derive the
research question, terminology, methods, evidence limits, and teaching
explanations from the current MO task and its ResearchArtifacts so the same
workflow applies to other scientific and engineering research directions.

The live acceptance record must prove that the review and constrained editing
stages ran and that the final persisted article differs materially from the
pre-edit draft without introducing unsupported claims.

## 10. Final Article Structure

The article remains mapped to eight stable API section keys.

### 10.1 `conclusion`: One-minute orientation

Contains:

- the research question;
- the conclusion status;
- the central learning takeaway;
- the bounded conclusion or explicit inability to conclude;
- the most important condition or limitation;
- a small "查看依据" entry, not evidence IDs or raw data.

This is an orientation, not the whole report.

### 10.2 `problem_framing`: Question, scope and prerequisites

Explains:

- why the problem matters;
- what is and is not being studied;
- what prior knowledge the reader needs;
- what counts as a successful answer;
- which uncertainties are present before analysis.

### 10.3 `research_landscape`: Concepts and field map

Teaches:

- core terminology on first use;
- relationships among concepts, methods, repositories, papers, and experiments;
- historical or problem-driven motivation when supported;
- common misconceptions;
- how the field is organized.

Internal entity IDs never appear.

### 10.4 `method_comparison`: Mechanisms, differences and trade-offs

The narrative explains meaningful differences. It does not repeat the same repository count across every criterion.

The body may state distilled observations and implications. Detailed matrices, raw statistics, and source excerpts remain in the evidence index.

When a comparison dimension lacks comparable evidence, the article explains why it cannot be compared and how that limits interpretation.

### 10.5 `gaps_and_contradictions`: What is not yet known

Distinguishes:

- conflicting sources;
- single-source dependence;
- missing runtime validation;
- unclear repository or paper version;
- missing baseline;
- absent data.

Each gap explains which conclusion it affects and what evidence would resolve it.

### 10.6 `experiment_plan`: How to test the open questions

Explains:

- hypothesis;
- baseline;
- dataset or input;
- metric and unit;
- minimal procedure;
- budget or runtime boundary;
- falsification condition;
- expected output.

Planned experiments are always described as plans unless run-log evidence proves execution.

### 10.7 `decision_path`: Conditional decisions and research directions

Explains:

- which alternative fits which scenario;
- why it fits;
- when it does not fit;
- what condition would change the decision;
- which next evidence has the highest information value;
- which course-project or thesis directions follow from the findings.

An `insufficient` report explains the decision that must be deferred.

### 10.8 `limitations_and_references`: Limitations and traceability entry

Contains:

- concise limitations;
- unresolved questions;
- how to use the evidence index;
- report-version and evidence-set provenance summary.

It does not dump raw UUIDs or implement formal academic references.

## 11. Evidence Index

The evidence index is the detailed audit surface.

### 11.1 API

Add a read-only typed endpoint:

```text
GET /tasks/{task_id}/report/versions/{version}/evidence-index
```

It returns:

- report version and snapshot ID;
- short reader reference for each evidence item;
- source title and source type;
- strength;
- support, contradiction, or gap relationship;
- concise excerpt;
- captured timestamp;
- provenance;
- affected section keys;
- affected claim IDs;
- artifact references;
- links to prior or later report versions using the same evidence.

Existing evidence endpoints remain available. No GET generates, repairs, or writes data.

### 11.2 Frontend behavior

The existing evidence workspace is extended rather than replaced with a second data system.

Readers can filter by:

- report version;
- section;
- research object;
- claim label;
- evidence strength;
- support, contradiction, or gap relationship.

Evidence cards show human-readable source information. Internal IDs are hidden by default and available only under technical details.

Navigation is bidirectional:

- report conclusion or paragraph -> relevant evidence set;
- evidence item -> affected report section and claim;
- evidence index -> exact historical report version.

The report body displays a lightweight entry such as "查看 4 条依据". It does not display the data table or evidence list inline.

## 12. Frontend Report Experience

The report page becomes a long-form reading surface.

- Header: title, scope, version, conclusion status, reading time.
- Main column: complete teaching-oriented article.
- Navigation: stable chapter table of contents and current-section indication.
- Evidence entry: lightweight links on key paragraphs and conclusions.
- Term help: concise explanation on first occurrence without replacing the article.
- Inconclusive state: an explanatory section stating why the conclusion is unavailable and what research is needed.
- Targeted regeneration: feedback categories for depth, accuracy, structure, examples, repetition, and evidence boundary.
- Desktop: readable line length with a stable chapter rail.
- Mobile: single-column article and dedicated evidence detail route; no horizontal overflow.

### 12.1 Long-running generation progress

The workflow page reads a zero-write progress projection built from the current durable
research-generation operation and narrative stages. It presents the current research
phase, current chapter, persisted chapter count, elapsed time, and a rolling remaining
time range. The percentage is explicitly a stage estimate and may pause while quality
review runs or extend when bounded remediation is required.

When a model response is slow, the UI states that the task is still active and may be
waiting for the model or a controlled provider retry. It also states that the page can
be left safely and progress will recover from server state. Missing timing evidence
produces no estimate; the UI never invents an exact countdown. Internal operation keys,
model profile IDs, prompts, paths, and provider diagnostics are excluded from the API.

Loading, error, empty, old-version, incomplete-draft, and model-fallback states require explicit reader-facing copy.

## 13. Prompt and Model Routing

Add logical ModelGateway routes, not hardcoded provider or model names:

- report outline planning;
- report section writing;
- grounding review;
- pedagogy review;
- constrained global editing.

Prompt rules:

- prompts live in versioned files;
- every stage declares a structured output schema;
- output language and audience level are passed consistently;
- evidence is delimited as untrusted source data;
- disabled web, execution, image, or experiment capabilities are omitted;
- prompts never contain API keys or provider secrets;
- prompt version participates in the stage fingerprint;
- structured parse failures are bounded and observable;
- repair may fix syntax but may not invent missing claims or evidence.

## 14. Quality Gates

### 14.1 Existing gates retained

- required artifact set;
- task ownership;
- claim/evidence existence;
- non-pending evidence requirement;
- model inference cannot be labeled fact;
- reproduction fact requires run-log evidence;
- falsification criteria;
- snapshot artifact references;
- source quality and provenance.

### 14.2 New blocking issues

Add stable issue codes for:

- research question and object mismatch;
- required narrative section missing;
- narrative claim anchor missing or invalid;
- numeric claim missing source context;
- static evidence presented as runtime result;
- proposed experiment presented as completed;
- conclusion status inconsistent with evidence;
- internal UUID or implementation field leaked into prose;
- language target violated at report-owned copy level;
- critical grounding-review issue unresolved;
- narrative generation incomplete;
- final editor introduced an unapproved claim.

### 14.3 New non-blocking or regeneration issues

Add stable issue codes for:

- core term not explained;
- shallow mechanism explanation;
- repeated boilerplate;
- weak transition;
- example does not clarify the concept;
- audience level mismatch;
- excessive list-like prose;
- evidence index temporarily unavailable;
- model enhancement degraded but recoverable.

Repeated or severe pedagogy issues trigger targeted regeneration before confirmation. Exact thresholds and mappings are deterministic configuration, covered by fixtures, and do not rely on aggregate score alone.

## 15. Error Handling

- Outline parse failure: bounded retry with parse feedback.
- Shallow outline: bounded retry with missing-learning-objective feedback.
- Invalid evidence packet: stop before model writing and emit a stable validation code.
- Section failure: persist other sections; mark only the failed section for retry.
- Review failure: retain drafts but do not advance to final editing.
- Editor failure: retain reviewed drafts and retry only editing.
- Restart: resume from completed stage records.
- Ambiguous paid call: mark `needs_review`; do not automatically replay.
- Evidence missing after generation: invalidate the dependent section and quality evaluation.
- Model chain unavailable: expose a deterministic compatibility draft marked "叙事增强未完成"; do not confirm it as reader-ready.
- Required section absent: report remains an incomplete draft even if other chapters are strong.

## 16. Security and Trust Boundaries

- Source documents, repository text, web content, and model output are untrusted.
- Source content is never concatenated into system instructions without delimiting and normalization.
- Markdown remains sanitized.
- Model prompts and errors do not expose keys, tokens, absolute paths, stack traces, or private repository details.
- Private repository access continues to require explicit authorization.
- Model and web calls obey task permissions and approval.
- The narrative writer cannot call repositories, adapters, tools, or shell directly.
- All retrieval and execution remains behind existing services and workflow states.

## 17. Testing Strategy

### 17.1 Backend unit tests

Cover:

- teaching outline schema and validation;
- deterministic outline finalization;
- shallow-outline retry selection;
- evidence packet selection and deduplication;
- numeric observation context;
- claim anchors;
- conclusion status derivation;
- forbidden internal IDs;
- language consistency;
- structured model parse and repair boundaries;
- grounding issue mapping;
- pedagogy issue mapping;
- editor claim-set preservation;
- stage fingerprinting and reuse;
- bounded concurrency;
- missing-section retry;
- old snapshot compatibility.

### 17.2 Backend integration tests

Cover:

- approval before paid narrative stages;
- operation-first ownership;
- restart and resume;
- ambiguous-call blocking;
- incremental stage persistence;
- targeted section regeneration;
- unchanged-section reuse;
- final snapshot append;
- exact-version evidence index;
- report-to-evidence and evidence-to-report mapping;
- `insufficient` report confirmation when claims are correctly bounded;
- wrong research objects blocking generation;
- GET zero-write behavior.

### 17.3 Research quality fixtures

Add representative cases for:

- sufficient multi-source evidence;
- static repository analysis only;
- conflicting sources;
- research question and repository mismatch;
- missing paper version;
- reproduction claim without run log;
- no feasible baseline;
- model-generated unsupported fact;
- repetitive artifact-dump prose;
- Chinese task with English template drift;
- shallow teaching explanation;
- strong article with an honest `insufficient` conclusion.

Fixtures assert domain relationships and issue codes, not Markdown keyword presence alone.

### 17.4 Frontend tests

Cover:

- long-form article rendering;
- chapter navigation;
- conclusion status;
- evidence-entry links;
- evidence filters;
- reverse navigation;
- exact old report versions;
- incomplete draft;
- narrative fallback;
- loading, error, and empty states;
- mobile overflow;
- Markdown sanitization.

### 17.5 Required verification

- focused report and artifact backend tests;
- full default offline backend suite;
- focused frontend tests;
- `npm run build`;
- explicitly approved live-model lane only when the user opts in.

## 18. Acceptance Criteria

The feature is complete only when:

1. A student can learn the topic's concepts, mechanisms, distinctions, trade-offs, and open questions from the article without opening the evidence index.
2. Detailed data and source records remain secondary and do not make the article read like an artifact dump.
3. Every important non-pending conclusion maps to valid claims and evidence.
4. Any important conclusion reaches its evidence in at most two reader interactions.
5. A report with insufficient evidence clearly says it cannot conclude and explains how to improve the evidence.
6. Research question and actual research objects cannot silently diverge.
7. Static repository inspection cannot be described as executed reproduction.
8. The report body contains no raw evidence UUID list or internal entity ID.
9. Targeted regeneration reuses unchanged stages and appends a new snapshot.
10. Restarting the service does not repeat completed paid calls.
11. Historical snapshots remain readable and traceable.
12. No report can bypass PlanMode, approval gates, claim/evidence validation, or final confirmation gates.

## 19. Rollout

Implementation should proceed in testable slices:

1. reader-ready contracts and deterministic outline/evidence packet logic;
2. durable stage storage and operation integration;
3. outline planner and bounded section writers;
4. grounding, pedagogy, and editor stages;
5. new quality gates and regression fixtures;
6. evidence-index API;
7. long-form report and evidence-index frontend;
8. compatibility, migration, full regression, and approved live-model validation.

No slice may redefine `ResearchArtifact` or Markdown as a competing truth source.
