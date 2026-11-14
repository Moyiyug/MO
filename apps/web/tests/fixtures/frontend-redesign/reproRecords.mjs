// Additional evidence cases layered over installReproFlows. These are fabricated
// logs and metrics for UI verification, not evidence of a reproduced experiment.
export function addReproRecords(fixture) {
  const log = (id, stream) => ({ path: `.mo/logs/${id}.${stream}`, sha256: `fixture-${id}-${stream}` })
  const step = (id, seq, extra = {}) => ({ id, seq, stage: 'experiment', kind: 'command', command: 'python compare.py', purpose: '固定样本检索验证', status: 'verified', verified: true, exit_code: 0, started: 100 + seq, finished: 101 + seq, logs: { stdout: log(id, 'stdout'), stderr: log(id, 'stderr') }, ...extra })
  const observation = (id, value) => ({ id: `obs-${id}`, metric: 'recall', value, unit: 'percent', step_id: id, line: 2, text: `recall = ${value}`, stream: 'stdout', log: log(id, 'stdout') })
  const steps = [
    step('duplicate-early', 1, { metrics: { recall: 80 }, observations: [observation('duplicate-early', 80)] }),
    step('duplicate-late', 2, { metrics: { recall: 90 }, observations: [observation('duplicate-late', 90)] }),
    step('failure-no-metric', 3, { command: 'python failing_fixture.py', purpose: '失败但仍有完整日志', status: 'failed', verified: false, exit_code: 1, outcome: 'failed', observations: [], tail: '离线失败输出' }),
    step('missing-stream', 4, { command: 'python missing_fixture.py', status: 'failed', verified: false, exit_code: 1, observations: [] }),
    step('bad-hash', 5, { command: 'python changed_fixture.py', observations: [observation('bad-hash', 95)] }),
  ]
  fixture.logResponses.set('duplicate-early:stdout', { status: 200, text: '第一轮离线样本\nrecall = 80\n结束\n' })
  fixture.logResponses.set('duplicate-late:stdout', { status: 200, text: '第二轮离线样本\nrecall = 90\n结束\n' })
  fixture.logResponses.set('failure-no-metric:stdout', { status: 200, text: '失败步骤仍保留 stdout；没有指标也可读取。\n' })
  fixture.logResponses.set('failure-no-metric:stderr', { status: 200, text: '离线错误：输入不符合条件。\n' })
  fixture.logResponses.set('missing-stream:stdout', { status: 404, text: '日志不可用或校验失败' })
  fixture.logResponses.set('missing-stream:stderr', { status: 200, text: '仍可读取的 stderr 样本。\n' })
  fixture.logResponses.set('bad-hash:stdout', { status: 404, text: '日志不可用或校验失败' })
  fixture.logResponses.set('s4-evidence-lost:duplicate-late:stdout', { status: 404, text: '日志不可用或校验失败' })
  const timeline = [
    { type: 'approval', approval_id: 'allow-once', tool: 'run_and_verify', call_id: 'allow-call', kind: 'tool', reason: '本次运行命令需要许可', detail: { command: 'python compare.py', cwd: '.', effect: 'exec' }, ts: 100 },
    { type: 'approval_decided', approval_id: 'allow-once', outcome: 'allowed-once', ts: 101 },
    { type: 'tool', call_id: 'allow-call', name: 'run_and_verify', result: '{"ok":true,"note":"离线工具返回样本"}', ts: 101.5 },
    { type: 'approval', approval_id: 'reject-once', tool: 'fetch_asset', call_id: 'reject-call', kind: 'tool', reason: '下载额外资料需要许可', detail: { url: 'https://example.invalid/extra-data', effect: 'network' }, ts: 102 },
    { type: 'approval_decided', approval_id: 'reject-once', outcome: 'rejected', ts: 103 },
    { type: 'approval', approval_id: 'allow-without-return', tool: 'run_and_verify', call_id: 'no-return-call', kind: 'tool', reason: '已允许但没有工具返回记录', detail: { command: 'python pending_fixture.py', cwd: '.', effect: 'exec' }, ts: 104 },
    { type: 'approval_decided', approval_id: 'allow-without-return', outcome: 'allowed-once', ts: 105 },
    { type: 'approval', approval_id: 'legacy-decision', tool: 'run_and_verify', reason: '旧记录没有保存完整对象', ts: 90 },
    { type: 'approval_decided', approval_id: 'legacy-decision', outcome: 'rejected', ts: 91 },
  ].map(item => ({ ...item, ts: 1794528000 + item.ts }))
  const report = '## 本次检查范围\n\n这是离线证据阅读样本。生命周期结束不代表目标验证通过；界面中的数据仅用于检查阅读、交互和证据定位，不是实验复现证据。\n\n每次命令都保留自己的记录。比较数值之前，需要先核对样本范围、输入条件以及对应日志，不能把后一轮的结果替代前一轮。\n\n## 仍需核对\n\n- 结论只覆盖指定目标与条件。\n- 缺失或变化的日志不能作为当前可核查的实测依据。\n- 允许命令不表示执行完成，执行返回也不表示验证通过。\n\n```text\n这是用于检查代码容器独立滚动的长输出：' + 'offline-evidence-line-'.repeat(18) + '\n```\n\n完整步骤、标准输出与错误输出可在运行记录中逐项查看。'
  const base = { stage: 'report', stage_zh: '结果与证据', steps, timeline, allowed_actions: [], report_md: report, unavailable_evidence: ['bad-hash'], evidence_notice: '部分历史日志不可重新核查。', comparison: { summary: '仅比较固定样本，不外推完整范围。', rows: [{ metric: 'recall', paper: 90, ours: 80, delta: -10, within_tol: false, unit: 'percent', observation_id: 'obs-duplicate-early', evidence: observation('duplicate-early', 80) }] } }
  fixture.runs['s4-records'] = fixture.run('s4-records', 'done', { ...base, verdict: 'blocked', verification: { target_verified: false, kind: 'test_suite', description: fixture.target.description, reason: '完整目标仍缺少验证证据' } })
  const targetMetric = { metric: 'recall', paper: 90, ours: 90, within_tol: true, unit: 'percent', evidence: observation('duplicate-late', 90) }
  fixture.runs['s4-example'] = fixture.run('s4-example', 'done', { ...base, target_metrics: [targetMetric], verification_target: { ...fixture.target, kind: 'readme_example', description: 'README 局部示例', source_ref: 'README.md#example' }, verdict: 'partially_reproduced', verification: { target_verified: true, kind: 'readme_example', description: 'README 局部示例', step_id: 'duplicate-late', source_ref: 'README.md#example' } })
  fixture.runs['s4-test-verified'] = fixture.run('s4-test-verified', 'done', { ...base, comparison: null, target_metrics: [targetMetric], unavailable_evidence: [], evidence_notice: null, verdict: 'reproduced', verification: { target_verified: true, kind: 'test_suite', description: fixture.target.description, step_id: 'duplicate-late', source_ref: fixture.target.source_ref } })
  fixture.runs['s4-evidence-lost'] = { ...structuredClone(fixture.runs['s4-test-verified']), id: 's4-evidence-lost', title: '历史验证记录：证据已失效', readonly: true, unavailable_evidence: ['duplicate-late'], evidence_notice: '目标所依赖的历史日志已缺失，当前无法重新核查。', target_metrics: [{ ...targetMetric, ours: null, evidence: null, within_tol: null }] }
  fixture.runs['s4-target-blocked'] = { ...structuredClone(fixture.runs['s4-test-verified']), id: 's4-target-blocked', title: '固定测试通过，整体验证仍受阻', verdict: 'blocked', summary: '固定测试之外的验证仍缺少条件。' }
  fixture.runs['s4-partial'] = fixture.run('s4-partial', 'done', { ...base, verdict: 'partially_reproduced', verification: { target_verified: false, kind: 'test_suite', description: fixture.target.description, reason: '只完成了部分样本' } })
  return { steps, timeline, observation }
}
