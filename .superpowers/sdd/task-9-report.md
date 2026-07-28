# Task 9 Report

## Scope and constraints

- Implements F-011, F-018, F-019, and F-020 while preserving R-001 through R-004.
- `report_writer` remains the only workflow entry and delegates to
  `ResearchReportOrchestrationService`.
- Artifact construction is committed before narrative generation starts.
- GET report/artifact paths were not changed and do not invoke the pipeline.
- Model routing uses logical routes and configured profile IDs only. No model name,
  endpoint, credential, header, generated narrative, or local absolute path is
  persisted in this report.

## Durable pipeline delivered

`ReaderReadyReportPipeline.generate(task_id)` now performs:

1. approved workflow, artifact-set, task, provenance, and research-object checks;
2. outline candidate generation;
3. deterministic outline finalization with a bounded second candidate;
4. deterministic section evidence packet construction;
5. bounded canonical section writes;
6. grounding review and targeted section regeneration;
7. pedagogy review and threshold-driven targeted regeneration;
8. constrained global editing;
9. a second durable grounding review bound to the exact edited drafts;
10. deterministic reader-report validation over pre-grounding, pedagogy, and
    post-grounding reviews;
11. pure rendering, deterministic quality evaluation, and one atomic snapshot append.

Every persisted stage resolves its route/profile identity, fingerprints its exact
inputs, calls `find_reusable`, claims and commits before a paid call, and commits
structured output immediately. Ambiguous calls become `needs_review`; a restart
cannot replay the same call. Downstream review/editor inputs include the persisted
section output fingerprints, so a changed fingerprint invalidates only dependent
stages.

The durable identity boundary now includes `logical_route` in the model, SQLite
table/upgrade, repository lookup and uniqueness condition, audit projection, and
input fingerprint. A route-only change therefore claims and calls a new stage.
Outline retry feedback and attempt number are passed to the real planner prompt,
while older injected two-argument planners remain compatible.

## Artifact-first resume

- A complete current artifact set is reused when narrative generation resumes.
- Narrative failure leaves the operation resumable from durable artifacts and stage
  rows.
- An ambiguous artifact-building operation with no complete durable artifacts remains
  blocked.
- Legacy projection is fail-closed by default. Only callers that explicitly pass
  `allow_legacy_reader_fallback=True` may use it, and those snapshots remain
  `reader_ready=false`.
- A versioned plan must be explicitly approved; task status cannot substitute for
  approval. Planless compatibility never constructs the paid reader pipeline.
- A snapshot-append contender that observes a completed winner reuses both the
  winner snapshot and its quality evaluation without rendering a second snapshot.

## TDD evidence

- Initial new module import: expected RED (`ModuleNotFoundError`).
- Behavior RED: 8/8 pipeline tests failed on the unimplemented `generate`.
- Fingerprint regression RED: changing only the stored section output fingerprint did
  not initially rerun dependent review/editor stages.
- Review-fix durable identity RED: 3 failures proved that `logical_route` was absent
  from the result model, lookup/table boundary, and distinct-route claim behavior.
- The remaining review-request tests were added after the first implementation pass
  and are therefore reported honestly as review regressions, not TDD RED evidence.
  They cover exact post-edit grounding, real default validator success, reader issue
  persistence, approval, retry feedback, fail-closed fallback, SQLite upgrade, and
  the two-session snapshot winner window.
- GREEN after implementation:
  - focused pipeline/storage/orchestration regression set: 38 passed;
  - expanded report/prompt/workflow/API set: 104 passed;
  - all unit files in four isolated batches: 758 passed;
  - all non-live integration files in two isolated batches: 97 passed.
- The first monolithic unit run completed with 14 expected compatibility failures:
  13 old fake-gateway workflow tests had not explicitly opted into legacy behavior,
  and one direct table fixture lacked the new route. After explicit test opt-in and
  a backward-compatible table default of `legacy`, all four unit batches passed.
- A subsequent system-temp ACL lock caused setup-only errors. Re-running with unique
  worktree-local `--basetemp` directories and cache disabled produced the counts
  above.

## Live-model smoke

- No live request was made in this review-fix round, as requested.

## Review-fix expansion

The separate fix commit expands the initial six-file implementation only where the
review required durable route identity, prompt retry inputs, SQLite compatibility,
explicit workflow test fallback, and their focused storage/workflow tests. Unrelated
runtime checkpoint deletions and local pytest/smoke scratch directories are excluded.
