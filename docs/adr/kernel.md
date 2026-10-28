# ADR: MO agent kernel (`mo_api/kernel`)

Status: accepted 2026-10-28. Plan: `docs/plans/2026-10-28-agent-kernel.md`; dsh concept map: `docs/plans/dsh-mapping.md`.

## Decision
Build a provider-neutral agent kernel inside the API process, following DeepSeek Harness
(dsh) designs reimplemented in Python (no copied code):

- `loop.py` – step loop; `control.py` cancel / interject / wait-idle; `limits.py` ceilings.
- `tools/` – `ToolSpec` (JSON-schema args + effect class), per-session frozen `ToolSet`
  (sorted, hashed), result spill to files, builtin tools.
- `context/compaction.py` – append-only compaction with start/summary/end lock events.
- `session/` – JSONL event log (one writer per session), replay/resume.
- `sandbox/` – seam + native backends (bwrap, Seatbelt, Windows best-effort, optional Docker),
  modes read-only / workspace-write / danger-full-access, enforcement full|partial.
- `permissions/` – fail-closed approvals (allowed-once / rejected / cancelled / unavailable),
  per-session policy ask|never, network whitelist.
- `hooks.py` – event bus; persistence, SSE and telemetry are subscribers.
- `profiles/` – YAML agent profiles (prompt + tools + permissions + model + limits).

## Compatibility
`MO_AGENT_KERNEL` defaults to `on`; `MO_AGENT_KERNEL=0|off` leaves every legacy code path untouched. With `on`, business
turns still run through `AgentTurnRuntime`'s domain logic, but via `KernelTurnRuntime`, which
adds the kernel infrastructure (frozen tool set check, JSONL session log, hook events,
profile resolution, compaction). Per-flow switches: `MO_KERNEL_PROPOSAL`, `MO_KERNEL_GUIDED`,
`MO_KERNEL_REPORT`, `MO_KERNEL_QA`, `MO_KERNEL_REPO` (default: follow the master switch).

## Gates
`scripts/kernel/gate.sh both` runs proposal tests, the fast suite, report integration tests
under both switch values plus the web typecheck; failures already present on master are
listed in `scripts/kernel/baseline_failures.txt`.
