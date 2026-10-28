"""MO general agent kernel.

Python reimplementation of the *design* of DeepSeek Harness (dsh, MIT): agent loop with
cancel/interject/idle, frozen per-session tool sets, result spill, append-only compaction,
JSONL session log, subagents, sandbox seam with native OS backends, fail-closed approvals,
hook bus and YAML profiles. No dsh code is copied; see docs/plans/dsh-mapping.md.

The kernel is on by default; ``MO_AGENT_KERNEL=0`` (off) keeps the legacy runtime path.
"""
