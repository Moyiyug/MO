import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { DataTable } from './DataTable'

describe('DataTable', () => {
  it('names the region, sticks the row header, and marks the highlighted cell', () => {
    render(<DataTable
      caption="维度对比"
      columns={[{ id: 'a', header: '方案甲' }, { id: 'b', header: '方案乙' }]}
      rows={[{
        id: 'quality',
        header: '质量',
        headerTitle: '结果是否可靠',
        cells: [
          {
            conclusion: '表现好',
            badge: <strong className="mo-num">0.90</strong>,
            highlight: true,
            detail: <p>原文内容</p>,
          },
          null,
        ],
      }]}
    />)

    expect(screen.getByRole('region', { name: '维度对比' })).toBeInTheDocument()
    expect(screen.getByRole('rowheader', { name: '质量' })).toHaveAttribute('scope', 'row')
    expect(document.querySelector('td[data-highlight]')).toHaveTextContent('表现好')
    expect(screen.getByText('待补充')).toBeInTheDocument()
    expect(screen.getByText('原文内容').closest('details')).toBeInTheDocument()
    expect(document.querySelector('.mo-num')).toHaveTextContent('0.90')
  })
})
