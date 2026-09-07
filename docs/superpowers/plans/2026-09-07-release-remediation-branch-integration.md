# MO Release Remediation and Branch Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Preserve the unfinished Agent reliability work, integrate it with the reader-ready report implementation, document release operations, and advance `master` only after the merged result passes its release gates.

**Architecture:** Treat `codex/reader-ready-report` as the release-candidate baseline because it is a direct descendant of `master`. Convert the uncommitted changes in `codex/m16-frontend-rebuild` into one reviewable commit, merge that commit into a temporary integration branch, then fast-forward `master` to the verified integration head. Keep user-owned runtime files, screenshots, untracked test output, and rescue commits out of the merge.

**Tech Stack:** Git worktrees, FastAPI/Python 3.13/pytest, React 19/Vite 8/TypeScript/Vitest, Markdown operations documentation.

## Global Constraints

- Preserve PlanMode, approval interrupts, evidence gates, idempotency, and version history.
- Do not add model names, API keys, base URLs, or tokens to tracked files.
- Do not delete or restore unrelated dirty files in the main worktree.
- Do not run opt-in live-model tests without separate approval under AGENTS.md R-004.
- A branch may reach `master` only after backend tests, frontend tests, lint, build, and offline HTTP smoke checks pass on the merged commit.

---

### Task 1: Preserve the M16 reliability changes

**Files:**
- Modify: `apps/api/mo_api/adapters/model_gateway/gateway.py`
- Modify: `apps/api/mo_api/agents/model_protocol.py`
- Modify: `apps/api/mo_api/agents/runtime.py`
- Modify: `apps/api/mo_api/services/agent_failure_presentation.py`
- Modify: `apps/web/src/api/client.ts`
- Modify: `apps/web/src/features/agent/**`
- Test: existing modified backend and frontend test files in the M16 worktree

**Interfaces:**
- Consumes: current `codex/m16-frontend-rebuild` working tree.
- Produces: one commit containing only the 29 tracked reliability and context-document changes.

- [x] **Step 1: Review the tracked diff and confirm `git diff --check` succeeds.**
- [x] **Step 2: Run the focused Agent backend tests.**
- [x] **Step 3: Run frontend unit tests, contract tests, lint, and production build with bounded workers.**
- [x] **Step 4: Commit only the 29 tracked files; exclude `output/` and temporary pytest directories.**

### Task 2: Build the isolated release candidate

**Files:**
- Merge source: `codex/reader-ready-report`
- Merge source: the Task 1 M16 reliability commit
- Create: `.worktrees/release-remediation`

**Interfaces:**
- Consumes: two reviewed source commits.
- Produces: `codex/release-remediation` with a traceable merge commit.

- [x] **Step 1: Create `codex/release-remediation` from `codex/reader-ready-report` in an ignored worktree.**
- [x] **Step 2: Merge the M16 reliability commit without deleting either source branch.**
- [x] **Step 3: Resolve conflicts by retaining reader-report schemas and prompts while preserving typed Agent failures, transport timeouts, and authoritative server-state handling.**
- [x] **Step 4: Run `git diff --check` and inspect the merge diff against both parents.**

### Task 3: Add the release operations runbook

**Files:**
- Create: `docs/operations/MO_RELEASE_REMEDIATION_RUNBOOK.md`

**Interfaces:**
- Consumes: the audited defects, merged file layout, and approved project commands.
- Produces: one operator-facing runbook covering preflight, rollout, smoke, incident response, rollback, and branch cleanup.

- [x] **Step 1: Document configuration and data backup preflight without exposing secret values.**
- [x] **Step 2: Document P0 defect diagnosis and recovery procedures.**
- [x] **Step 3: Add exact deterministic test, build, and offline smoke commands.**
- [x] **Step 4: Add live-model approval boundary, release decision record, and rollback procedure.**

### Task 4: Verify and merge to master

**Files:**
- Verify: all tracked files in `codex/release-remediation`
- Update: `master` branch reference

**Interfaces:**
- Consumes: the integrated release candidate and runbook.
- Produces: a locally merged `master` with fresh verification evidence.

- [ ] **Step 1: Run the complete backend suite with all live flags disabled.**
- [ ] **Step 2: Run frontend contracts, bounded-worker unit tests, lint, and production build.**
- [ ] **Step 3: Run offline API/UI smoke checks for health, demo seed, task creation, plan approval, Agent terminal failure, and report endpoints.**
- [ ] **Step 4: Fast-forward `master` to the verified integration commit without touching unrelated working-tree files.**
- [ ] **Step 5: Verify the final branch ancestry, status, and test evidence; keep source and rescue branches until a later explicit cleanup.**
