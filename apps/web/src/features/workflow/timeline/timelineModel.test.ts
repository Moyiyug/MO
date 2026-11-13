import { describe, expect, it } from 'vitest'

import type { NodeStatus } from '@/types/enums'
import type { PlanStep } from '@/types/plan'

import { buildTimelineItems, currentTimelineNodeId, friendlyLogs, type TimelineItem } from './timelineModel'

function step(id: string, nodeId: string, dependsOn: string[] = []): PlanStep {
  return {
    id,
    node_id: nodeId,
    title: id,
    description: '',
    tool: 'repo_ingest',
    risk_level: 'low',
    requires_approval: false,
    expected_outputs: [],
    depends_on: dependsOn,
    user_editable: true,
    status: 'pending',
  }
}

describe('buildTimelineItems', () => {
  it('orders steps by dependency and numbers from 1', () => {
    const items = buildTimelineItems(
      [step('b', 'nb', ['a']), step('a', 'na')],
      {},
      {},
      false,
    )
    expect(items.map((item) => item.stepId)).toEqual(['a', 'b'])
    expect(items.map((item) => item.index)).toEqual([1, 2])
    expect(items[0].toolLabel).toBe('读取仓库资料')
  })

  it('ends stale waiting and running states without inventing successful steps', () => {
    const items = buildTimelineItems(
      [step('a', 'na'), step('b', 'nb'), step('c', 'nc'), step('d', 'nd')],
      { na: 'running', nc: 'waiting_user', nd: 'completed' },
      {},
      true,
    )
    expect(items.map((item) => item.status)).toEqual(['pending', 'pending', 'pending', 'completed'])
    expect(items.slice(0, 3).every((item) => item.statusUnconfirmed)).toBe(true)
    expect(currentTimelineNodeId(items)).toBeNull()
  })
})

describe('friendlyLogs', () => {
  it('drops debug, json, and key-value dumps, then keeps the last five readable lines', () => {
    const long = `普通说明${'字'.repeat(160)}`
    const logs = [
      '第一行保留',
      '{"a":1}',
      'DEBUG x',
      'a=1 b=2 c=3',
      '第二行保留',
      '第三行保留',
      '第四行保留',
      '第五行保留',
      long,
    ]
    const result = friendlyLogs(logs)
    expect(result).toEqual([
      '第二行保留',
      '第三行保留',
      '第四行保留',
      '第五行保留',
      `${long.slice(0, 160)}…`,
    ])
    expect(result.at(-1)?.endsWith('…')).toBe(true)
    expect(result.at(-1)?.length).toBe(161)
  })
})

describe('currentTimelineNodeId', () => {
  function item(nodeId: string, status: NodeStatus): TimelineItem {
    return {
      nodeId,
      stepId: nodeId,
      index: 1,
      title: nodeId,
      toolLabel: '',
      status,
      summary: null,
      logs: [],
      errorMessage: null,
      nextAction: null,
      highRisk: false,
    }
  }

  it('prefers the first waiting step, then running, then the last failure', () => {
    expect(currentTimelineNodeId([item('run', 'running'), item('wait', 'waiting_user')])).toBe('wait')
    expect(currentTimelineNodeId([item('run', 'running'), item('done', 'completed')])).toBe('run')
    expect(currentTimelineNodeId([item('f1', 'failed'), item('done', 'completed'), item('f2', 'failed')])).toBe('f2')
    expect(currentTimelineNodeId([item('done', 'completed')])).toBeNull()
  })
})
