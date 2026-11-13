import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { QueryState } from './QueryState'

it.each([
  [{ isEmpty: true }, '暂无内容'],
  [{ isNoMatch: true }, '无匹配结果'],
  [{ isBlocked: true }, '等待用户'],
])('pairs a cached view with refresh feedback (%j)', (cachedView, title) => {
  const retry = vi.fn()
  render(<QueryState hasData isError onRetry={retry} {...cachedView}><p>内容</p></QueryState>)

  expect(screen.getByText(title)).toBeInTheDocument()
  expect(screen.getByText('状态暂未同步')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '重试' }))
  expect(retry).toHaveBeenCalledOnce()
})
