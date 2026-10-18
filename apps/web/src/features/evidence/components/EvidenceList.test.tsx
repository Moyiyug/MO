import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { EvidenceItem } from '@/types'

import { EvidenceList } from './EvidenceList'

describe('EvidenceList', () => {
  it('shows a readable plain-text excerpt without html, image urls or hashes', () => {
    const item = {
      id: 'ev-1', task_id: 't', source_type: 'repo_file', source_uri: '0123456789abcdef0123456789abcdef', locator: null,
      quote_or_summary: '<details open><summary>结果</summary>![x](https://cdn.ul.run/i/0123456789abcdef0123456789abcdef.avif) 正文</details>',
      strength: 'strong', material_type: null, used_by: [], created_at: '2026-07-14T00:00:00Z',
    } as unknown as EvidenceItem
    const { container } = render(<EvidenceList items={[item]} onSelect={vi.fn()} />)
    expect(screen.getByText('结果 正文')).toBeInTheDocument()
    expect(container.textContent).not.toMatch(/<details|cdn\.ul\.run|[0-9a-f]{32}/)
  })
})
