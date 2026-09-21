import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { StatusGuide } from './StatusGuide'

describe('StatusGuide ornament defaults', () => {
  it('does not render a decorative label when ornamentLabel is omitted', () => {
    const { container } = render(
      <StatusGuide title="当前任务" whatNow="正在制定计划" />,
    )

    expect(screen.getByRole('status')).toHaveTextContent('当前任务')
    expect(
      container.querySelector('.pointer-events-none.absolute.right-4'),
    ).toBeNull()
  })

  it('renders an aria-hidden decorative label when ornamentLabel is provided', () => {
    render(
      <StatusGuide
        title="当前任务"
        whatNow="正在制定计划"
        ornamentLabel="SCAN"
      />,
    )

    expect(screen.getByText('SCAN').closest('[aria-hidden="true"]')).not.toBeNull()
  })
})
