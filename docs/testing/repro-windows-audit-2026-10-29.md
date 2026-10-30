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

## Round 2: Grok's real-Windows retest at b966510 (2026-10-29)

Results: `NotImplementedError` is gone, and SelectorEventLoop + `run_confined` returns ok. But every `workspace-write` command fails with `mo-lowbox: cannot label <ws> low-integrity`.

| # | Area | Finding (real Windows 11) | Severity | Status |
|---|---|---|---|---|
| 31 | sandbox root | `MO_KERNEL_WORKSPACE_ROOT=D:\MyProject\MO\runtime\kernel-workspaces` (set in the user's `.env`; the repo has no default). The unelevated Medium token has Administrators as deny-only, and the user only has *Authenticated Users: Modify*, so the user lacks WRITE_OWNER and `icacls /setintegritylevel` exits 5 with 拒绝访问. Under `%TEMP%` (Full control) it works. | **Critical** | **Fixed (needs Windows)**: new `kernel/workspace_root.py`. On Windows, an unset root becomes `%LOCALAPPDATA%\MO\kernel-workspaces`. A configured root is probed for labelling. If it can't be labelled, the root falls back to that location and the reason is returned as `workspace_root.note` from `/repro/runs` and `/kernel/runs`, shown on the repro home page and in the capability notes. If neither root can be labelled, the configured root is kept and the probe reports unavailable. Enforcement stays low-integrity/`partial` and is never silently dropped. |
| 32 | self-probe | `self_probe` labelled a tempfile dir, so it reported `available: true` while the real root failed | High | **Fixed**: the probe runs in a fresh subdir of the *effective* workspace root and removes it afterwards. `root_labelable()` runs the exact launcher icacls call. |
| 33 | errors | `_label` dropped icacls output | Medium | **Fixed**: the error includes `icacls exit N: <stderr> \| <stdout>`, decoded utf-8 → oem → mbcs → cp936, on one line, plus a hint ("needs Full control, e.g. under %LOCALAPPDATA%"). |
| 34 | repeat guard | after 2 infra failures the kernel short-circuits `INFRA_BROKEN` before the handler, so the repro guard never counted: no `REPEATED_CALL`, 0 steps | High | **Fixed**: `ToolSpec.skipped` hook (not in the provider schema, so the cache is unaffected). Kernel refusals (INFRA_BROKEN, REPEATED_FAILING_CALL) go through it. The repro guard counts by cmd+cwd, records a failed left-side step each time, and the 3rd identical call becomes `REPEATED_CALL` quoting the original last error. |
| 35 | steps | failed `bash` calls were never steps (plan stage stayed green) | High | **Fixed**: raised bash failures (runner failure, denial, crash) are recorded as `kind=bash` failed steps; bash is counted on the same key scheme. |
| 36 | text | INFRA_BROKEN showed `repro-#fd#ac#`: digit masking applied to the display text | Medium | **Fixed**: masking is only used for the comparison key; the message keeps the original `code: message`. |
| 37 | UI | 读仓库定计划 was green with failed bash; 探测环境 was green for a blocked run where all commands failed | High | **Fixed**: plan has failed steps → red. The last stage of a finished run with a non-good verdict (`blocked`/`not_reproduced`), no verified step, and either no own steps or no verified step in the whole run → `warn`. `report` is excluded. |
| 38 | reload | `uvicorn --reload` watched `runtime\kernel-workspaces` and logged reload warnings mid-run | High | **Fixed**: README/AGENTS dev command uses `--reload-dir apps/api/mo_api`. The Windows default/fallback root is also outside the repo. |
| 39 | timeout | wall clock 10.25 s for `timeout_s=5` | Low | **Tightened (needs Windows)**: `taskkill /T /F` bounded to 3 s, then `proc.kill()` (job KILL_ON_JOB_CLOSE). Draining after the kill is bounded to 3 s, then the pipes are closed. The remaining overhead is launcher start (python -I + icacls) inside the budget. |

Not changed: the dsh-style per-workspace SID + DACL grant backend. That needs WRITE_DAC rather than WRITE_OWNER, and the owner has it. It would let a non-Full-control root work, but it is a new ctypes token path that can't be tested off Windows. Relocating the root fixes the observed case with the existing, already-verified Low-IL path. Revisit if a user can't use `%LOCALAPPDATA%` either. Other kernel sessions whose workspace is outside the effective root (for example repo snapshots under `SANDBOX_WORKDIR_BASE=./runtime/repos`) can still hit #31 on such a disk.

Tests: `tests/unit/kernel/test_workspace_root_windows.py` (fallback/note/posix, cp936 icacls decode, probe-in-root, launcher label detail, bounded kill/drain); `test_loop.py` (unmasked INFRA_BROKEN + skipped hook); `test_repro_service.py` (short-circuit counting → REPEATED_CALL + steps; bash runner failure steps); `reproView.test.ts` (plan red, blocked probe warn, reproduced stays green).

## Round 3: Grok's retest2 at 75088095 (2026-10-29)

Retest2 passed except the PowerShell 5.1 items below. Per steering, the shell is now a **version-aware PowerShell profile**: `$PSVersionTable.PSVersion` is probed once per binary (`ps_version`, cached; off Windows the default is 5.1 for `powershell` and 7.0 for `pwsh`), and the prelude and rewrites are chosen per version. Approach follows dsh's `pwsh-local` (UTF-8 no-BOM console preamble) and `tool-pwsh-persistent` (exit code = `$LASTEXITCODE` when a native command ran, else `$?`) — ideas, not code.

| # | Area | Finding | Status |
|---|---|---|---|
| 40 | exit code | 5.1 + `2>&1`: python's stderr warning becomes NativeCommandError records, `$?`=False, the run reported exit 1 although python exited 0 | **Fixed (needs Windows)**: `PS_EXIT_SUFFIX` (own line) exits with `$LASTEXITCODE` if set (prelude resets it to `$null`), else `$?`. 7.2+ also sets `$PSNativeCommandUseErrorActionPreference=$false`. Edge: a failing cmdlet *after* a successful native command reports 0 (same as dsh). |
| 41 | encoding | 5.1 `>`/Out-File/Tee-Object write UTF-16LE | **Fixed**: 5.1 prelude sets `$PSDefaultParameterValues` `Out-File/Set-Content/Add-Content:Encoding=utf8` (5.1's utf8 has a BOM; `>` goes through Out-File). Tee-Object has no `-Encoding` in 5.1, so readers decode: new `kernel/textio.py` (`decode_bytes`: UTF-8 BOM, UTF-16 LE/BE BOM, BOM-less UTF-16LE heuristic). `read`/`grep`/`edit` use it; `_is_binary` no longer treats UTF-16 text as binary. 7.x already writes UTF-8 without BOM, so nothing is set there. |
| 42 | metrics | regex/metric checks defeated by ErrorRecord noise | **Fixed**: on Windows runs the checks match against raw *and* `clean_ps_noise` text (drops `At line:`, `+ …`, `~~~`, CategoryInfo/FullyQualifiedErrorId, strips the `python : ` prefix, BOM, NUL). `Test set results: loss= 0.7166 accuracy= 0.8340` → accuracy 0.834, loss 0.7166. |
| 43 | repeat guard | exit-0-but-unverified pygcn run → REPEATED_CALL ×4 with the success output as "last error" | **Fixed**: `expect` is part of the run_and_verify repeat key (fixing the verifier is a new call); an unverified exit-0 run returns `unverified_success` + a note to fix `expect.regex/metrics/files`; REPEATED_CALL for it says "exit 0, verifier did not match" instead of quoting stdout. |
| 44 | redirects | Tee/`>` into missing `runs\x\` fails at the end of the run | **Fixed**: parent dirs of relative redirect targets (`>`, `>>`, `2>`, `tee [-a]`, `Tee-Object [-FilePath]`, `Out-File [-FilePath]`) inside the workspace are created before running (note added); DirectoryNotFoundException gets a hint. |
| 45 | `ls -la` | `ls` is Get-ChildItem in both 5.1 and 7 on Windows; `-la` is a bad parameter | **Fixed**: safe rewrite at command start / after `;` `|` `{`: `ls/dir -l/-a/-la/-R…` → `Get-ChildItem [-Force] [-Recurse]`; bash payload gets `rewrites` + `note`. 5.1 only: leading `curl` → `curl.exe` (alias of Invoke-WebRequest; 7 removed the alias). 5.1 only: `&&`/`||` rewrite (pwsh 7 untouched). |
| 46 | ANSI | pwsh 7.2+ `$PSStyle` colours in captured output | **Fixed**: 7.2+ prelude `$PSStyle.OutputRendering='PlainText'`; 7.0/7.1 and 5.1 don't have `$PSStyle`. |
| 47 | capability_report | direct `python -c …capability_report` lacked the fallback note: `.env` not loaded | **Fixed**: `workspace_root.resolve` reads only `MO_KERNEL_WORKSPACE_ROOT` from the repo `.env` when the process env has no such key (process env still wins; injected env in tests never reads it). |
| 48 | no PowerShell | — | **Added**: `cmd.exe /d /s /c` fallback when neither pwsh nor powershell exists (no prelude/rewrites). |

Tests: `test_sandbox_platform.py` (probe-once version, 5.1 vs 7.4 vs 7.0 preludes, exit suffix order, ls rewrite ×2 versions, curl/chain only on 5.1, cmd fallback); `test_windows_round3.py` (BOM/UTF-16 decode, read tool on UTF-16 log, noise cleanup + metrics, redirect mkdir containment, unverified-success guard, `.env` root). Real-Windows only: actual exit code under 5.1 `2>&1`, file encoding on disk, version probe output.

## Round 4: Grok's retest3 at 8be80bc8 (2026-10-30)

Real Windows 11, Windows PowerShell 5.1.26100.9711 only (no pwsh 7, no GPU). 6 of 7 items passed:

- **0 shell/capability:** `powershell 5.1.26100.9711 (5, 1)`; the notes carry the D: icacls exit 5 and the `%LOCALAPPDATA%\MO\kernel-workspaces` fallback.
- **1 exit code:** a `warnings.warn` command exits 0 and is verified; `sys.exit(3)` with `expect.exit_code=3` is exit 3 and verified.
- **2 encoding:** reported as failed only against the expectation. `redir.txt` and `tee.txt` both start with `EF BB BF`; `runs/enc` was auto-created; `read` decodes both.
- **3 `ls -la`:** rewritten to `Get-ChildItem -Force`, exit 0, hidden files listed.
- **4 pygcn (`b1e640872826`):** `reproduced`, accuracy 0.809 vs 0.815 within tolerance, 0 REPEATED_CALL, and the "fix expect" note fired for an exit-0 unverified smoke.
- **5 micrograd (`134ae2138e7f`):** 3/3 values identical, `pytest` 2 passed; `partially_reproduced` because the notebook was skipped per the instructions.
- **6 UI:** Google/M3 style confirmed, ✓/✗ call rows.

pwsh 7 paths remain unverified on real hardware.

| # | Area | Finding | Status |
|---|---|---|---|
| 49 | stderr | 5.1 still renders native stderr under `2>&1` as NativeCommandError records in `stderr_tail` (`python : <string>:1: UserWarning: w`, `At line:1 char:391`, a `+ ... TCODE=$null;python -c …` code echo that leaks the prelude, CategoryInfo, FullyQualifiedErrorId) | **Fixed**: the `pwsh` tool post-processes stdout/stderr with `textio.strip_native_error_records`. It rewrites only *complete* records (head `name : msg`, optional `At line:` + `+ …` echo, then CategoryInfo + `FullyQualifiedErrorId : NativeCommandError`) back to the program's message, so the warning text survives, the prelude echo disappears, and ordinary `+ …` / `x : y` output is untouched. Exit code unchanged. (dsh avoids the records by running natives outside `2>&1` in its persistent host; post-processing gives the same visible result without changing user command semantics.) |
| 50 | encoding docs | Tee-Object on 5.1.26100 writes UTF-8 **with BOM**: it follows `$PSDefaultParameterValues['Out-File:Encoding']='utf8'` | **Docs fixed** in `ps_prelude` and `textio` (and #41 above is superseded on this point). UTF-16/BOM decoders kept for files written outside the prelude or by older builds. |
| 51 | UI | `sys.exit(3)` with `expect.exit_code=3`: `verified=true` but `outcome=failed` → red ✗, sr text 失败 | **Fixed**: `run_and_verify` reports `outcome=ok` when verified and the non-zero exit equals `expect.exit_code`; the web `callOutcome` treats a `{"verified": true …}` result as ok (old runs too). |
| 52 | imports | `python .mo\readme_example.py` → `ModuleNotFoundError: micrograd` (`sys.path[0]` is `.mo`) | **Fixed**: `run_confined` puts the workspace root on `PYTHONPATH` for every sandbox shell (bash and pwsh; a single path, so no `;`/`:` separator issue); the caller's env still wins. The Landlock launcher now runs `python -I` so a workspace file can't shadow stdlib modules in the unconfined launcher; the Windows launcher already used `-I`. |

Tests: `tests/unit/kernel/test_windows_retest3.py` covers record stripping (the exact retest3 text, multiple records with CRLF, and untouched ordinary output), `PYTHONPATH` in the defaults, and a real `python .mo/x.py` importing a repo package. `test_repro_units.py` covers an expected exit 3 → `ok`, and exit 4 → still failed. `reproView.test.ts` covers verified non-zero exit → ✓.
