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
    expect(screen.getByText('更准，更慢').closest('p')).toHaveTextContent('↑ 调大更准，更慢')
    expect(screen.getByText('更快，可能漏掉近邻').closest('p')).toHaveTextContent('↓ 调小')
    expect(screen.getByText('64').closest('p')).toHaveTextContent('典型值64')
    expect(screen.getByText('每层最多连几条边')).toBeInTheDocument()
    expect(document.getElementById('mech-param-M')).not.toHaveTextContent('典型值')
  })
})

describe('ParamCards polish', () => {
  it('drops self/cls and renders backticks as code', async () => {
    const { render, screen } = await import('@testing-library/react')
    const { ParamCards } = await import('./ParamCards')
    const base = { effect_up: '更慢', effect_down: '更快', typical: '' }
    const { container } = render(<ParamCards params={[
      { name: 'self', meaning: 'x', ...base },
      { name: 'cls', meaning: 'x', ...base },
      { name: 'fobj', meaning: '自定义目标 `fobj` 返回梯度', ...base },
    ] as never} />)
    expect(screen.queryByText('self')).toBeNull()
    expect(screen.queryByText('cls')).toBeNull()
    expect(container.querySelector('p code')?.textContent).toBe('fobj')
    expect(container.textContent).not.toContain('`')
  })
})

describe('ParamCards direction labels', () => {
  it('uses 开启/关闭 for switches and hides direction for text values', async () => {
    const { render } = await import('@testing-library/react')
    const { ParamCards } = await import('./ParamCards')
    const mk = (name: string, typical: string) => ({ name, meaning: 'm', effect_up: '会变慢', effect_down: '会变快', typical, locations: [], status: 'confirmed' })
    const { container } = render(<ParamCards params={[mk('augment', 'False'), mk('profile', 'default.yaml'), mk('ef', '64')] as never} />)
    expect(container.querySelector('#mech-param-augment')?.textContent).toContain('开启')
    expect(container.querySelector('#mech-param-augment')?.textContent).not.toContain('调大')
    expect(container.querySelector('#mech-param-profile')?.textContent).not.toMatch(/调大|调小|开启/)
    expect(container.querySelector('#mech-param-ef')?.textContent).toContain('调大')
  })
})
