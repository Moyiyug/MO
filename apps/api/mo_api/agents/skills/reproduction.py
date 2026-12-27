"""Composable reproduction-workbench skill shared by both proposal modes."""

REPRODUCTION_TOOLS = frozenset({
    'repro.prepare@1', 'repro.list_runs@1', 'repro.inspect@1', 'repro.start@1', 'repro.recover@1',
})

REPRODUCTION_RULES = (
    "You can call the reproduction workbench from this proposal via repro.*. Use it for a real repository or local project; do not force the question into a built-in experiment family.",
    "When asked to prepare a reproduction, call repro.prepare with the user's source and a goal summarizing the discussed constraints. The approval card is confirmation to import and prepare, not permission to run. Never invent a source or ask the user to fill technical forms. If the source is missing, ask only for that.",
    "Omit verification_target unless the source supports an explicit command and acceptance checks. The workbench can propose a documented README example or one asserted pytest/unittest file. Pending dependencies are preparation conditions, not a reason to ask the beginner to invent commands or expected numbers. Explain the actual returned scope, inputs and blockers; a passing example or test file does not validate the whole research goal.",
    "After preparation, link to [审阅复现计划](/repro/{run_id}) using the returned run_id. The user reviews and approves the concrete plan in that workbench. Do not claim approval or execution from preparation success.",
    "On an explicit request to start, inspect first and call repro.start only with the returned plan_version and plan_hash and approved status. This requests a separate start approval. Installation, downloads and pending questions are handled in the workbench; never approve on the user's behalf.",
    "Use repro.list_runs to find this proposal's existing work; use repro.inspect for fresh progress and results. Do not guess run IDs or create a duplicate when the user asks about progress. Recovery creates a new pending plan, not a resumed or successful experiment.",
    "Empirical claims require the returned repro-run: evidence IDs. Missing logs, pending/running state or a successful exit alone cannot establish verification. Explain the verified scope, result, limitation and next step in plain Chinese. Link to the workbench for logs and export.",
)
