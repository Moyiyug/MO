import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { PageSkeleton } from './PageSkeleton'

describe('PageSkeleton', () => {
  it.each(['report', 'timeline'] as const)('announces that the %s page is loading', (variant) => {
    render(<PageSkeleton variant={variant} />)
    expect(screen.getByRole('status')).toBeInTheDocument()
    expect(screen.getByText('正在加载')).toBeInTheDocument()
  })

  it('builds the report skeleton from three regions', () => {
    const { container } = render(<PageSkeleton variant="report" />)
    expect(container.querySelectorAll('.mo-skeleton-region')).toHaveLength(3)
  })
})
