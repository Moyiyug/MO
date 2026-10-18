/** 仅开发用：用假数据渲染所有节点状态的流程图，以及欢迎页，便于截图/目检。不参与生产构建。 */
import { createRoot } from 'react-dom/client'

import WorkflowFlowchart from '@/features/workflow/WorkflowFlowchart'
import type { NodeStatus } from '@/types/enums'
import type { PlanStep } from '@/types/plan'
import '../index.css'

const titles: Array<[string, string, NodeStatus]> = [
  ['repo_ingest', '仓库调研', 'completed'],
  ['code_understanding', '代码理解', 'completed'],
  ['paper_research', '论文与资料补充', 'running'],
  ['repro_assess', '复现评估', 'waiting_user'],
  ['compare', '多仓库对比', 'pending'],
  ['report', '报告生成', 'pending'],
  ['extra_a', '失败的示例步骤', 'failed'],
  ['extra_b', '已跳过的示例步骤', 'skipped'],
]

const steps = titles.map(([node_id, title], i) => ({
  id: `s${i}`,
  node_id,
  title,
  description: '',
  tool: 'repo_ingest',
  risk_level: i === 3 ? 'high' : 'low',
  requires_approval: i === 3,
  expected_outputs: [],
  depends_on: i > 0 && i < 6 ? [`s${i - 1}`] : [],
  user_editable: true,
  status: 'approved',
})) as unknown as PlanStep[]

const statuses = Object.fromEntries(titles.map(([id, , st]) => [id, st])) as Record<string, NodeStatus>
const params = new URLSearchParams(location.search)

createRoot(document.getElementById('root')!).render(
  <div style={{ padding: 16 }}>
    <section className="mo-flowchart mo-grain" aria-label="预览">
      <WorkflowFlowchart
        steps={params.has('empty') ? [] : steps}
        nodeStatuses={statuses}
        onSelectStep={() => undefined}
      />
    </section>
  </div>,
)
