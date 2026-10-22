# Agent tool-calling evals (not collected by pytest)

Real-model routing / tool-trigger eval. Runs the real runtime against a *copy* of a MO
database (high-risk tools stop at the approval card, so nothing irreversible runs).

    cd apps/api
    .venv/bin/python -m mo_api.tests.evals.run_agent_eval --db /path/to/mo.db --label after \
        --out /workspace/p5/agent-shots/tools/eval-after.md

Metrics: skill routing accuracy, tool-trigger precision/recall, false-trigger rate (no_tool / no_mutate cases), wrong-tool rate, average
proposed calls per turn, mistake/refusal rate, failed turns.

## Lens quality eval

`run_lens_eval.py` is not collected by pytest. `--help` and `--dry-run` make zero model calls and print `model_calls=0`.

```text
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/run_lens_eval.py --dry-run
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/run_lens_eval.py --summarize --out output/lens-remediation/run-1
```

`--dry-run` prints 58 journeys in one round and 116 across two rounds, with `model_calls=0`. `--live` requires `--base-url` and `--out`, and refuses port 8000. It appends every attempt. A clean success can be skipped; an old failure stays in the summary and keeps the exit code at 1. A changed prompt, fixture, code, or rubric hash refuses to append and exits 2. `--collect-checks` stops before an answer. `--answer-map` submits only a pre-approved card for the actual question hash. An unmatched question is `awaiting_oracle` and is not complete. `--summarize` only rereads the directory.

`serve_lens_eval.py` wraps an existing app and records transport attempts for requests that send `X-Lens-Sample`. It does not copy routes or call a recipe itself. A missing usage value stays null.
