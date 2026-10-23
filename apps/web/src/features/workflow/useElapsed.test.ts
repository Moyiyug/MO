import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useWorkflowStore } from '@/stores/workflowStore'

import { elapsedPhase, noteNodeElapsed, resetElapsedClock, useElapsed } from './useElapsed'

describe('useElapsed', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-10-23T02:00:00Z'))
    resetElapsedClock()
  })
  afterEach(() => vi.useRealTimers())

  it('does not leak a clock between tasks that share node ids', () => {
    noteNodeElapsed('report_writer', 'running', '2026-10-23T01:00:00Z', 'task-a')
    noteNodeElapsed('report_writer', 'running', '2026-10-23T01:59:50Z', 'task-b')
    act(() => useWorkflowStore.getState().reset('task-b'))
    const { result } = renderHook(() => useElapsed('running', 'report_writer'))
    expect(result.current).toBe(10)
    act(() => useWorkflowStore.getState().reset('task-a'))
    const again = renderHook(() => useElapsed('running', 'report_writer'))
    expect(again.result.current).toBe(3600)
  })

  it('restarts after waiting for approval instead of counting the wait', () => {
    act(() => useWorkflowStore.getState().reset('t'))
    noteNodeElapsed('report_writer', 'running', '2026-10-22T19:34:30Z', 't')
    noteNodeElapsed('report_writer', 'waiting_user', '2026-10-22T19:34:31Z', 't')
    noteNodeElapsed('report_writer', 'running', '2026-10-23T01:59:30Z', 't')
    noteNodeElapsed('report_writer', 'running', '2026-10-23T01:59:31Z', 't')
    const { result } = renderHook(() => useElapsed(elapsedPhase('running'), 'report_writer'))
    expect(result.current).toBe(30)
    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(result.current).toBe(32)
  })

  it('keeps the earliest stamp inside one running segment', () => {
    act(() => useWorkflowStore.getState().reset('t'))
    noteNodeElapsed('n', 'running', '2026-10-23T01:59:00Z', 't')
    noteNodeElapsed('n', 'running', '2026-10-23T01:59:40Z', 't')
    const { result } = renderHook(() => useElapsed('running', 'n'))
    expect(result.current).toBe(60)
  })
})
