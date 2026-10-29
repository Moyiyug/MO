# Repro agent — Windows vs Linux audit (2026-10-29)

Trigger: user's Windows 11 (no GPU, uv installed) pygcn run. Evidence (screenshots):
- 装环境: `run_and_verify uv venv .venv -p 3.11` failed 10x, later 28x, identical command, all red X.
- 读仓库定计划: `list workspace files` and `test shell` both failed — i.e. *every* sandboxed command failed.
- Stages showed a green check although every step under them failed.

Fixes were verified on Linux with Windows mocked. The root cause was confirmed on a real Windows box. Items marked **needs Windows** must be
confirmed on a real Windows box (see `grok-windows-repro-prompt.md`).

## Root cause (confirmed on a real Windows 11 box)

Real-machine investigation (Grok, read-only, at 80491b6, Windows 11, Windows PowerShell 5.1, no pwsh):

1. **Primary: every sandboxed command crashed before starting.** The API runs under `uvicorn --reload`.
   On Windows, uvicorn with reload uses `_WindowsSelectorEventLoop` (`uvicorn/loops/asyncio.py`,
   `config.py use_subprocess=reload`) and ignores the Proactor policy set in `main.py`. On a selector
   loop `asyncio.create_subprocess_exec` (`kernel/sandbox/runner.py`) raises a bare
   `NotImplementedError`, so `list workspace files`, `test shell` and `uv venv` all failed the same way.
   The sandbox itself works: under a Proactor loop `dir`, `echo`, `uv --version` succeed, and `uv venv`
   succeeds when `UV_CACHE_DIR` points into the workspace.
2. **Secondary:** without a workspace `UV_CACHE_DIR`, `uv venv` fails with os error 5 on
   `%LOCALAPPDATA%\uv\cache` because the Low-integrity child can't write the profile.
3. **Why it looked like a black box and looped 10–28×:**
   - `str(NotImplementedError())` is `''`, so the model and the UI got an empty error.
   - The repro repeat guard counted only *returned* failures, not raised ones, and keyed on the full args (`purpose` was reworded every time).
   - The kernel had no generic doom-loop detection.
4. **Why stages showed green:** the UI marked every visited stage `done` regardless of how its steps ended.

My earlier hypotheses are kept below as findings 6–8. They were fixed defensively, but they are **not** the cause: the shell was Windows PowerShell 5.1, not a WindowsApps pwsh alias.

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
| 23 | runner | `create_subprocess_exec` on Windows selector loop (uvicorn --reload) → NotImplementedError | **Critical (root cause)** | **Fixed**: Popen in a worker thread on Windows / selector loops; timeout + cancel kill tree; spawn errors → `process not started` (tested on an explicit SelectorEventLoop with create_subprocess_exec patched to raise) |
| 24 | kernel | crash text empty (`NotImplementedError()`), retryable-looking | High | **Fixed**: type + message + 3-frame traceback + `[process not started / runtime error]`, non-retryable; after 2 consecutive infra failures command tools are refused (`INFRA_BROKEN`) |
| 25 | repro guard | crashes (non-ToolError) not counted | High | **Fixed**: counted for any exception except cancellation |
| 26 | UI | stage done without a verified step | High | **Fixed**: setup/smoke/experiment need a verified step; otherwise `warn` (amber ⚠); all-failed → `failed`; failed rows show outcome code when no tail |
| 27 | probe | `shell` hard-coded `pwsh` | Medium | **Fixed**: actual `select_shell()` kind |
| 28 | caches | UV/pip caches only set by the repro service | High | **Fixed**: `run_confined` defaults UV_CACHE_DIR, UV_PYTHON_INSTALL_DIR, PIP_CACHE_DIR (+ Windows TEMP/TMP, UV_TOOL_DIR, UV_PYTHON_BIN_DIR) into the workspace for every entry point; caller env wins |
| 29 | network | uv python downloads now hit `releases.astral.sh` first (uv ≥ Mar 2026), then github.com → *.githubusercontent.com | Medium | **Fixed**: `releases.astral.sh` whitelisted |
| 30 | shell | Windows PowerShell 5.1 has no `&&`/`\|\|` | High | **Fixed**: quote/brace-aware rewrite to `a; if ($?) { b }` only for 5.1 (pwsh untouched); item 13 superseded |
| 22 | backend stage status | server Flow has no per-stage failed state (UI derives it) | Low | Unfixed (UI fix suffices) |

## Tests added
- `tests/unit/repro/test_repro_service.py`: raised-failure counting + rewording, scale-card not counted, PowerShell background regex.
- `tests/unit/kernel/test_loop.py`: identical-failure refusal; changing error / success resets.
- `tests/unit/kernel/test_sandbox_platform.py`: runner-rule narrowing, WindowsApps alias skip, real-shell self-probe (mocked).
- `apps/web/src/features/repro/reproView.test.ts`: failed stage state, collapse + error line.
