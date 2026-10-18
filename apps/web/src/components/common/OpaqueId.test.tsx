import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { OpaqueId } from './OpaqueId'

describe('OpaqueId', () => {
  it('hides a 32-hex id behind a copy button', () => {
    const hash = 'b091e5e500b94743bd6903cd7fbd88d5'
    render(<OpaqueId value={hash} label="仓库 ID" />)
    expect(screen.queryByText(hash)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '复制仓库 ID' })).toBeInTheDocument()
  })
  it('shows ordinary text unchanged', () => {
    render(<OpaqueId value="论文调研" />)
    expect(screen.getByText('论文调研')).toBeInTheDocument()
  })
})
