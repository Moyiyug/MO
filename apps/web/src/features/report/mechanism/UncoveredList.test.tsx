import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { UncoveredList } from './UncoveredList'

describe('UncoveredList', () => {
  it('lists the reason in Chinese and the hint location', () => {
    render(<UncoveredList items={[{
      what: '保存索引',
      reason: 'cap_files',
      hint: { path: 'hnswlib/hnswalg.h', start_line: 10, end_line: 12, symbol: null, language: 'cpp' },
    }]} />)

    expect(screen.getByText('未覆盖（1 项）')).toBeInTheDocument()
    expect(screen.getByText(/保存索引/)).toHaveTextContent('超出文件上限')
    expect(screen.getByText(/保存索引/)).toHaveTextContent('hnswlib/hnswalg.h:L10-L12')
  })
})
