import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { ParamCard } from '@/types'

import { ParamCards } from './ParamCards'

const params: ParamCard[] = [
  { name: 'ef', meaning: '搜索时保留的候选数', effect_up: '更准，更慢', effect_down: '更快，可能漏掉近邻', typical: '64', locations: [], status: 'confirmed' },
  { name: 'M', meaning: '每层最多连几条边', effect_up: '图更密', effect_down: '图更稀', typical: null, locations: [], status: 'confirmed' },
]

describe('ParamCards', () => {
  it('shows meaning, both directions, and a typical value when present', () => {
    render(<ParamCards params={params} />)

    expect(document.getElementById('mech-param-ef')).toHaveClass('mo-mech-param')
    expect(document.getElementById('mech-param-ef')).toHaveTextContent('搜索时保留的候选数')
    expect(screen.getByText('↑ 调大：更准，更慢')).toBeInTheDocument()
    expect(screen.getByText('↓ 调小：更快，可能漏掉近邻')).toBeInTheDocument()
    expect(screen.getByText('典型值：64')).toBeInTheDocument()
    expect(screen.getByText('每层最多连几条边')).toBeInTheDocument()
    expect(document.getElementById('mech-param-M')).not.toHaveTextContent('典型值')
  })
})
