# Repro agent — Windows vs Linux audit (2026-10-29)

Trigger: user's Windows 11 (no GPU, uv installed) pygcn run. Evidence (screenshots):
- 装环境: `run_and_verify uv venv .venv -p 3.11` failed 10x, later 28x, identical command, all red X.
- 读仓库定计划: `list workspace files` and `test shell` both failed — i.e. *every* sandboxed command failed.
- Stages showed a green check although every step under them failed.

Everything below was verified on Linux with Windows mocked. Items marked **needs Windows** must be
confirmed on a real Windows box (see `grok-windows-repro-prompt.md`).

## Root cause (best evidence without a Windows box)

1. **Guard bypass (confirmed by test).** The repro repeat guard (`repro/service.py::_guard_repeats`)
   only counted failures *returned* by `run_and_verify`. When the sandbox runner *raises*
   (`SANDBOX_RUNNER_FAILED`, denial, etc.) the counter never moved, and the key was the full args JSON,
   so a reworded `purpose` (“create venv with python 3.11” → “create venv”) reset it. Result: unlimited
   identical retries (10 / 28).
2. **Runner-failure misclassification (confirmed by test).** `windows.py` RUNNER_RULES treated any
   exit-1/2 stderr line containing `can't open file` as “launcher failed”. uv exits 2 on errors and
   Python prints `can't open file '…train.py'` for the child's own mistakes → real command errors became
   `SANDBOX_RUNNER_FAILED` ToolErrors whose message contained only one line (stderr hidden from model/UI).
3. **Every command failing (needs Windows).** The old self-probe ran `cmd /c exit 0` *read-only*, so the
   backend reported “available” while real calls (PowerShell, workspace-write labelled root) could fail
   before running. Most likely concrete causes, in order:
   a. `pwsh` resolved to a `…\WindowsApps\pwsh.exe` app-execution alias (Store/winget install), which
      CreateProcessAsUser with the restricted Low-IL token cannot launch (error 1920/5);
   b. Low-integrity child cannot write `%TEMP%` (profile is Medium IL) — uv/pip temp dirs → os error 5;
   c. `icacls /setintegritylevel` on the workspace failing (`mo-lowbox: cannot label …`).
   Now the probe runs the selected shell in workspace-write mode writing a file and keeps stderr, so a
   broken host reports “no sandbox: <reason>” instead of failing every step.

## Findings

| # | Area | Issue | Severity | Status |
|---|------|-------|----------|--------|
| 1 | repro guard | raised failures not counted; key includes purpose/timeout | Critical | **Fixed** 2f236cb (key=cmd+cwd normalized, counts ToolErrors except ASK_SCALE_FIRST/BACKGROUND/CREDENTIAL; refusal quotes last error + concrete alternatives) |
| 2 | kernel loop | no generic doom-loop detection | High | **Fixed** 2f236cb: `AgentLoop` refuses a call identical (tool+args) to one that failed 3x with the same normalized error (`REPEATED_FAILING_CALL`); a different error or any successful write/exec resets |
| 3 | win classify | `can't open file` rule swallowed child errors | High | **Fixed** 7d3ac07 (only `win_launch.py': [Errno` / `No module named 'mo_api'`) |
| 4 | bash tool | SANDBOX_RUNNER_FAILED hid stderr | High | **Fixed** 7d3ac07 (stderr tail in message; resolution says retrying is pointless) |
| 5 | run_and_verify | exception step tail lacked error code | Medium | **Fixed** 7d3ac07 |
| 6 | win shell | WindowsApps pwsh alias unlaunchable under restricted token | High | **Fixed (needs Windows)** skip alias → System32 powershell.exe |
| 7 | win probe | probe not representative (cmd, read-only) | High | **Fixed (needs Windows)** real shell + workspace-write + file write, stderr kept |
| 8 | env | `%TEMP%`/`TMP` outside workspace → Low-IL write denied | High | **Fixed (needs Windows)** TEMP/TMP=.cache/tmp, UV_TOOL_DIR, UV_PYTHON_BIN_DIR, UV_NO_MODIFY_PATH |
| 9 | uv venv | no fallback guidance | Medium | **Fixed** note: `uv python find 3.11`, `uv python list`, `py -0p`, `-p <python.exe>`, `python -m venv` |
| 10 | UI | stage green with all steps failed | High | **Fixed** ae54b4a: stage `failed` state (red X) when ≥1 finished step and none verified |
| 11 | UI | step list shows no reason; 28 identical rows | Medium | **Fixed** ae54b4a: first error line under the step; consecutive same command+error collapsed “×N” |
| 12 | background | PowerShell `Start-Process/Start-Job` dodged the no-background rule | Medium | **Fixed** (regex) |
| 13 | shell syntax | Windows PowerShell 5.1 rejects `&&` | Medium | **Partly**: note added when the parser error appears; model prompt already says PowerShell |
| 14 | cwd | `Set-Location -LiteralPath '<rel>'` / `cd '<rel>'` break on a `'` in the dir name | Low | Unfixed |
| 15 | long paths | `.cache\uv-python\…` under a deep workspace may exceed MAX_PATH (no LongPathsEnabled) | Medium | Unfixed — **needs Windows** |
| 16 | net | python-build-standalone download (github.com / objects.githubusercontent.com) needs egress grant | Medium | Existing approval flow; **needs Windows** confirmation it surfaces |
| 17 | encoding | UTF-8 prelude + PYTHONUTF8; ANSI (cp936) fallback decode | Low | OK by tests; native tools printing OEM cp437 unverified |
| 18 | kill tree | `taskkill /T /F` + job object KILL_ON_JOB_CLOSE | Low | OK by code; **needs Windows** timeout test |
| 19 | venv paths | planner/probe use `.venv\Scripts\python.exe`; PATH prepends Scripts | — | OK |
| 20 | symlinks | `UV_LINK_MODE=copy`; junction escape covered by realpath containment | Low | OK |
| 21 | integrity labels | label rollback via SDDL verified only by mocks | Medium | **needs Windows** |
| 22 | backend stage status | server Flow has no per-stage failed state (UI derives it) | Low | Unfixed (UI fix suffices) |

## Tests added
- `tests/unit/repro/test_repro_service.py`: raised-failure counting + rewording, scale-card not counted, PowerShell background regex.
- `tests/unit/kernel/test_loop.py`: identical-failure refusal; changing error / success resets.
- `tests/unit/kernel/test_sandbox_platform.py`: runner-rule narrowing, WindowsApps alias skip, real-shell self-probe (mocked).
- `apps/web/src/features/repro/reproView.test.ts`: failed stage state, collapse + error line.
