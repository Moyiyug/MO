import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AgentAtlasField } from './AgentAtlasField'

describe('AgentAtlasField', () => {
  it('is a non-interactive decorative drawing', () => {
    render(<AgentAtlasField />)

    const field = screen.getByTestId('agent-atlas-field')
    expect(field).toHaveAttribute('aria-hidden', 'true')
    expect(field).toHaveAttribute('focusable', 'false')
    expect(field).toHaveClass('pointer-events-none')
  })
})
