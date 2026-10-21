# Agent tool-calling evals (not collected by pytest)

Real-model routing / tool-trigger eval. Runs the real runtime against a *copy* of a MO
database (high-risk tools stop at the approval card, so nothing irreversible runs).

    cd apps/api
    .venv/bin/python -m mo_api.tests.evals.run_agent_eval --db /path/to/mo.db --label after \
        --out /workspace/p5/agent-shots/tools/eval-after.md

Metrics: skill routing accuracy, tool-trigger precision/recall, false-trigger rate (no_tool / no_mutate cases), wrong-tool rate, average
proposed calls per turn, mistake/refusal rate, failed turns.
