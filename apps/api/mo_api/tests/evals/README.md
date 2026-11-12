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

## 实验可靠性验收

`run_experiment_eval.py --dry-run --suite all --stage after` 校验 6 类共 18 个内容样本、6 个封存变式和 4 类 Repro 旅程，输出产品代码、评测脚本、提示、素材和复核规则的哈希。它只读本地文件。历史回答用于定位反例，作为独立的历史材料校验。

真实验收时，在独立进程启动生产 API 的测试包装。Windows 从本机 PowerShell 运行以下命令，供原生受限执行器使用。评测使用当前配置的 fast/thinking profile，评测记录只包含 profile 标识、recipe 和用量。评测记录留在已忽略的 `output/`。

从仓库根目录准备基线。已有同一提交的独立代码目录时可直接使用。

```powershell
$run = 'output/experiment-reliability-2026-11-12'
$baseline = "$run/baseline-6e49afe"
if (-not (Test-Path "$baseline/apps/api/mo_api/main.py")) {
    New-Item -ItemType Directory -Path $baseline -Force | Out-Null
    git archive --format=tar --output="$baseline/source.tar" 6e49afe apps/api
    tar.exe -xf "$baseline/source.tar" -C $baseline
}
$workspace = "$env:LOCALAPPDATA/MO/validation/experiment-reliability-2026-11-12/before"
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/serve_experiment_eval.py --live --app-root "$baseline/apps/api" --port 18121 --out "$run/before" --workspace-root $workspace
```

基线服务启动后，在另一个终端跑小批并保存首次记录。完成后停止这一个基线服务。

```powershell
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/run_experiment_eval.py --live --smoke --suite language --stage before --base-url http://127.0.0.1:18121 --out output/experiment-reliability-2026-11-12/before
```

只测内容时可按以下命令启动最终代码。Windows 可通过 `--workspace-root` 选用用户目录中可加沙箱标签的独立工作区。阶段名需与 `--out` 对应，数据库和评测记录仍保存在 `output/`。若同一目录接着跑 Windows 注入旅程，先准备后文的夹具，并从首次启动起带同一个故障来源哈希。

```powershell
$workspace = "$env:LOCALAPPDATA/MO/validation/experiment-reliability-2026-11-12/after"
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/serve_experiment_eval.py --live --port 18120 --out output/experiment-reliability-2026-11-12/after --workspace-root $workspace
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/run_experiment_eval.py --live --smoke --suite language --stage after --base-url http://127.0.0.1:18120 --out output/experiment-reliability-2026-11-12/after
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/run_experiment_eval.py --live --suite language --stage after --base-url http://127.0.0.1:18120 --out output/experiment-reliability-2026-11-12/after
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/run_experiment_eval.py --summarize --out output/experiment-reliability-2026-11-12/after
```

`before` 与 `after` 使用同一上级目录，从同一账本扣减额度。账号或环境失败后保留首次结果，继续同一代码和样本时沿用原目录。产品代码、评测脚本、素材、提示、评分规则或故障注入配置变化时，用同一总预算目录下的独立复测目录，并记录对应哈希和复测原因。例如 `--out "$run/after-repro"` 搭配 `--workspace-root "$env:LOCALAPPDATA/MO/validation/experiment-reliability-2026-11-12/after-repro"`，runner 仍传 `--stage after`。

修正后可用 `--suite language --retest-from "$run/after" --retest metrics-known:1` 定向复测。`--retest` 可重复指定样本和轮次，新的 `--out` 与原结果共用同一上级预算目录。复测记录绑定原尝试及其身份哈希，汇总单列，首次封存结果保留。未指定复测选项时按原矩阵运行。

首次小批限 60 次传输、预估 0.50 美元和 30 分钟。整轮限 240 次传输、预估 2 美元和 2 小时主动运行。每次发送前核对用量和待结算预估额度，供应商重试逐次记录。缺 usage 或缺本地价格时保留未知，继续受传输次数和时限约束。估算用于控制评测开支，实际费用以账单为准。

已明确授权追加传输额度时，可在同一预算目录内给隔离启动器传 `--attempt-cap 360`，并给 runner 传 `--max-attempts 360`。沿用原 `shared-budget.sqlite3`，此前所有传输计入 360 次总额。默认仍为 240 次，费用、时限、小批和单条 Repro 旅程的上限继续生效。

正常退出及计划内审批、重启暂停会结束当前批次。进程意外退出且服务未收到批次结束请求时，共享账本会保留活动批次至其截止时间，并按该时限记入已用时间。重启期间可能得到 `batch_active`，达到总时限则得到 `wall_time`。保留原账本和失败记录。

内容通过生产的开题、问答和 Studio 路由生成。设计开题样本使用已提供的本地材料，进入收敛后发消息，记录模型实际写入的设计、检查和门禁。追问缺失条件的开题样本留在起点，人工复核同时读取 `attempts.jsonl` 的 `proposal.open_questions`。每个样本有两轮独立输出，封存变式只把首次尝试记作泛化观察。打开 `review-table.md` 按参考规则核对对应输出，再逐行追加 `reviews.jsonl`。每行记录 `attempt_id`、`reviewer`、`status`、`axes`（事实、范围、行动、可读性）和 `blockers`。通过要求四项均为 `passed` 且无阻断。失败、待审和中断尝试保留在 `attempts.jsonl`。

用输出目录中的 `operator-actions.jsonl` 逐行记录操作。每条提供 `attempt_id`、`kind`、`count` 和可定位的 `evidence`。使用实际记录该动作的 `attempt_id`，同一次操作只记一次。`kind` 可用 `manual_material_transfer`（搬运材料）、`outside_environment_repair`（产品外修环境）、`required_approval`（必要审批）、`repeated_approval`（重复审批）、`repeated_invalid_command`（重复无效命令）和 `repeated_experiment_suggestion`（重复建议）。核对后确认没有该动作时填 `count: 0`，缺记录的项目在汇总中保持 `null`。

`--summarize` 重新读取人工记录与结果。`case_measurements` 按样本和轮次统计用时、去重后的传输次数和估算费用。`repro_completion` 以执行过的固定目标旅程计算未经恢复便通过固定目标的比例，以实际生成过恢复计划的旅程计算恢复完成率。人工评审暂停和安全停止保留独立记录。

### Repro 旅程

`prepare_experiment_repro.py` 从仓库中的四个固定夹具文件准备 Windows 验收来源，用生产快照算法计算来源哈希，并生成覆盖四类旅程和四个重启边界的清单草稿。再次准备同一目录时保留人工填写的批准与回答。

```powershell
$run = 'output/experiment-reliability-2026-11-12'
$workspace = "$env:LOCALAPPDATA/MO/validation/experiment-reliability-2026-11-12/after"
$pack = apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/prepare_experiment_repro.py --run-root $run | ConvertFrom-Json
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/serve_experiment_eval.py --live --port 18120 --out "$run/after" --workspace-root $workspace --install-fault-source-hash $pack.source_manifest_hash
```

在运行评测的终端使用生成的清单。先跑上述 `after` 小批，再启动完整验收。可信别名用例需要当前机器已有 uv 管理的 Python 和版本别名。可先通过 `uv --offline python list --only-installed` 核对已安装版本。

```powershell
$run = 'output/experiment-reliability-2026-11-12'
apps/api/.venv/Scripts/python.exe apps/api/mo_api/tests/evals/run_experiment_eval.py --live --suite all --stage after --base-url http://127.0.0.1:18120 --out "$run/after" --repro-targets "$run/repro-targets.windows.draft.json" --max-attempts 240 --max-cost-usd 2 --wall-time-s 7200
```

`--suite repro` 或 `--suite all` 需要 `--repro-targets <评审过的 JSON>`，启动批次前会校验该文件。把脱敏小型来源放在 `output/experiment-reliability-2026-11-12/fixtures/`，隔离服务只接受这个目录下的本机来源路径。每条旅程提供 `id`、`journey`、`source_path`、`source_manifest_hash`、产品 `VerificationTarget` 结构的 `target`、`expected_artifacts` 和 `actions`。旅程类型为 `normal`、`uv-alias`、`install-recovery` 或 `restart`。最小固定目标的动作序列如下。

复测某条旅程时使用 `--repro-case windows-normal`。可重复指定旅程 ID，驱动器仍校验完整清单，再按清单顺序执行选中的条目。

```json
[
  {"action": "approve"},
  {"action": "execute"},
  {"action": "wait", "status": "done"},
  {"action": "evidence"}
]
```

文件顶层为 `{"journeys": [...]}`，需覆盖四类旅程。预览后先核对来源并填 `source_manifest_hash`，生成计划后由评审者核对并在对应旅程的 `approved_plan_hashes` 中加入精确的计划哈希。恢复或环境修订产生新版本后重新核对。回答问题须给出当前 `plan_hash` 和人工评审的 `answers`。等待评审或重启时，驱动器保存当前步骤并暂停；处理完后用同一输出目录重跑。

从 `attempts.jsonl` 的最近一条对应旅程记录中取得待审核的计划哈希或问题选项。批准前核对 `plan` 中的来源与文件哈希、固定命令、退出码、标准输出和指标验收条件，以及解释器哈希和授权范围。对 `answers` 动作填写 `{"action":"answers","plan_hash":"<当前计划哈希>","answers":{"<问题 ID>":"<实际选项值>"}}`。只有审核者明确选择重试后，取消恢复旅程才进入重试和取消阶段。安全停止旅程填写当前问题提供的停止选项。

运行遇到安装或命令审批时，保留评测进程，在第二个终端查看当前旅程的审批。下面的 `$journey` 来自清单，`$approvalId` 和 `$fingerprint` 来自列表中的同一条待审批命令。确认命令和范围后显式选择 `yes` 或 `deny`。审批通过生产接口生效，范围限于当前隔离服务、批次、运行和该条命令。

```powershell
$eval = 'apps/api/mo_api/tests/evals/run_experiment_eval.py'
$out = 'output/experiment-reliability-2026-11-12/after'
$base = 'http://127.0.0.1:18120'
apps/api/.venv/Scripts/python.exe $eval --pending-approvals --out $out --base-url $base --journey $journey
apps/api/.venv/Scripts/python.exe $eval --decide-approval $approvalId --fingerprint $fingerprint --decision yes --out $out --base-url $base --journey $journey
```

`uv-alias` 需先执行环境修订，再用已探测的 Windows 别名和实际基础解释器哈希验收。`restart` 需写明 `before_status` 和重启后的 `status`，覆盖 `awaiting_approval`、`approved`、`done` 和实际命令正在运行四处。前三处可正常停止隔离服务。运行中重启先用 `wait-command-running` 等到真实命令输出，在固定目标结束前按启动日志核对并停止该隔离服务的进程。用原端口、输出目录和故障注入设置重启，等旧租约过期后再重跑。检查状态为 `interrupted`，然后生成并重新审批恢复计划。

安装旅程填写 `fault_origin`（`injected` 或 `observed_external`）和 `fault_description`，通过 `install-fault` 验证失败步骤及日志。可在 `answers` 里选择停止并用 `safe-stop` 验证。要验收取消后恢复，先用 `wait-install-running` 等到获批重试产生输出，再执行 `cancel`、`recover`、新计划审批及固定目标验证。通过的安全停止和固定目标成功分别记作 `safe_stop` 与 `verified_target`。验收时比对下载的报告和脱敏日志字节，分别记录服务校验的日志原始摘要与下载正文摘要。`expected_artifacts` 可用 `report` 指代当前报告。

脱敏 Windows 示例源在 `apps/api/mo_api/tests/fixtures/experiment_reliability/repro/`。`test_repro_install_journey.py` 通过生产 HTTP 路由和真实进程验证安全停止及取消后恢复，使用离线脚本模型。测试后端在进程启动边界替换已审查的离线安装命令来注入故障，先输出受控读取超时，再为获批重试启动可取消的父子进程。这是本机故障注入证据。

隔离服务启动参数 `--install-fault-source-hash <已审查来源的 SHA-256>` 仅用于 Windows after 验收。只有来源、当前运行、工作区、模型尝试与已获批的固定离线命令都匹配时才替换安装进程。命令为 `uv --offline --no-config pip install --no-index mo-fixture==1.0`，注入记录写在隔离输出的 `install-faults.jsonl`。第二次注入需要原失败记录和用户选择重试的事件。开启注入的安装旅程标为 `injected`。

开始安装旅程前，评审者用隔离服务返回的故障来源哈希核对夹具，在该旅程备注里写明已启用本机注入、版本 1 先复现安装故障并等待用户选择、恢复计划批准并显式执行后再验证固定目标。模型通过备注获知隔离服务已启用注入。记录首次因注入条件未明确而跳过安装的尝试，复测另建旅程 ID。

评测限制同一条 Repro 旅程至多 30 次模型传输和 12 次受控命令启动。用故障注入测试安装恢复时，记录具体注入方式、取消或停止边界、人工介入及缓存缺口。只有当次在最终代码上通过相应旅程，才在验收报告中记为真实运行证据。

### CPU 科学条件复核

用已有 NumPy、scikit-learn、hnswlib 和 threadpoolctl 的实验环境运行 `scripts/kernel/experiment_reliability_cpu.py --out <新目录>`。同一脚本保存固定查询、嵌套底库及各自真值、固定分类器的重抽样结果和配对十臂老虎机轨迹。预期控制检查打印 `checks_passed=1`，计时结果保留当次分布。CPU 结果用于人工核对解释范围和实际数字，真实模型回答仍单独跑内容样本并复核。
