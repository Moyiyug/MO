# P1-27 Hybrid slot report: the server decides content, the model only does the wording (implemented 2026-10-12, P0–P3)

Design: `docs/maintenance/2026-10-12-hybrid-slot-report-design.md`. Branch: `refactor/p1-write-first` (PR #7).

## Switches (none of them changes the current default)
| Setting | Default | Meaning |
|---|---|---|
| `REPORT_FLOW` | `write_first` | Set to `slot` to enable this flow. `legacy` is kept as well; all three flows coexist. |
| `REPORT_SLOT_VERBALIZE` | `llm` | `template` = pure-template report with zero model calls (P0). |
| `REPORT_SLOT_MAX_CALLS` | 14 | Hard cap on paid calls per report. Once reached, the remaining chapters use templates; no error is raised. |
| `REPORT_SLOT_BENCHMARK_BACKFILL` | `false` | Fill gaps from external benchmark sites (may be unreachable from mainland China). Off by default. |
| `REPORT_SLOT_BENCHMARK_TIMEOUT_S` / `REPORT_SLOT_BENCHMARK_URLS` | 3 s / empty | Short timeout; failures are skipped silently; results are only listed in the quick-read section as "external reference, not verified by MO". |

## Code
- `services/slot_report.py` (pure functions, no model calls, no network):
  - building slots;
  - one owner chapter per fact;
  - template sentences;
  - removing "未说明" (unspecified) from the table;
  - decision rules;
  - conclusion status;
  - checking model sentences: numbers, Latin-script names, absolute wording, coverage, repeated explanations;
  - template fallback;
  - quick read.
- `ReaderReadyReportPipeline._generate_slot`:
  1. Outline → evidence packets → comparison table (cached; numbers are attributed by code).
  2. Slot plan, recorded as stage `slot_build`.
  3. One JSON call per chapter, stage `section_verbalize`. The "limitations" chapter and chapters without fact slots make no call.
  4. One batched stance check, covering only model-written sentences and non-numeric table cells.
  5. A failing sentence is replaced by its template sentence.
  6. Template sentences and numeric table cells get rule-based support links (`rule:slot-template` / `rule:table-numbers`).
  7. Publication level (`write_first.decide`) → snapshot.
- Per-section regeneration also uses this flow when `REPORT_FLOW=slot`. Only the target chapter is rewritten (one call plus stance); other chapters come from cache.
- Conclusion status is computed by code (`_conclusion_status_override`), so it is identical in the conclusion text, the header line, and the snapshot field.
- `provenance.slot_trace` (new field, additive only) records, per sentence, whether it came from the model or a template and why a template was used.
- Progress step names: `slot_build`, `section_verbalize`, `claim_stance_check`/`recheck`, and the write_first stages `section_write_cited` and `method_comparison_table_*` were added to the progress mapping (previously missing).
- Prompt: `prompts/reader_report/section_slots.v1.md`. Model: `SlotVerbalization`.
- `services/benchmark_backfill.py`: optional, off by default.

## Tests (offline, no model, no network)
- `tests/unit/test_slot_report.py` (12 cases):
  - unique fact owners;
  - no numbers without a source;
  - no repetition across chapters;
  - no "未说明" in the table;
  - conclusion status computed from evidence;
  - a single measurement is never ranked;
  - an invented number, an unknown name, or absolute wording replaces only that sentence;
  - missing slots are filled in;
  - repeated explanations are rejected;
  - backfill degrades silently on failure or timeout;
  - progress step names are registered.
- `tests/unit/test_slot_pipeline.py` (5 cases, fake gateway replaying the whole flow):
  - the call count stays bounded;
  - bad model sentences do not reach the reader;
  - template mode makes no report model calls;
  - hitting the call cap falls back to templates instead of failing;
  - a retry reuses every cached stage, and per-section regeneration rewrites only that chapter;
  - stage names are registered.

## Not done (P4, needs owner approval)
One paid real validation run (t11-type task, `REPORT_FLOW=slot`). After it passes, decide whether to switch the default.
