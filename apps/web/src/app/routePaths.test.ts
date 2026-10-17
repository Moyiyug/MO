import { describe, expect, it } from 'vitest'
import { routePaths } from './routePaths'

describe('routePaths', () => {
  it('builds canonical Agent and Task URLs', () => {
    expect(routePaths.agent.new()).toBe('/agent/new')
    expect(routePaths.agent.conversation('c/1')).toBe('/agent/c%2F1')
    expect(routePaths.tasks.detail('t 1')).toBe('/tasks/t%201')
    expect(routePaths.tasks.reportSection('t1', 'decision_path')).toBe(
      '/tasks/t1/report/decision_path',
    )
  })

  it('builds the basis section URL', () => {
    expect(routePaths.tasks.section('t/1', 'basis')).toBe('/tasks/t%2F1/basis')
  })
})
