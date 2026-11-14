import { describe, expect, it } from 'vitest'

const moduleSources = import.meta.glob<string>(
  [
    '../../../features/agent/**/*.{ts,tsx}',
    '../../../features/tasks/**/*.{ts,tsx}',
    '../../../features/plan/**/*.{ts,tsx}',
    '../../../features/workflow/**/*.{ts,tsx}',
    '../../../features/research-artifacts/**/*.{ts,tsx}',
    '../../../features/evidence/**/*.{ts,tsx}',
    '../../../features/comparison/**/*.{ts,tsx}',
    '../../../features/report/**/*.{ts,tsx}',
    '../../../app/layouts/GlobalShell.tsx',
  ],
  { eager: true, query: '?raw', import: 'default' },
)

function sourceFor(suffix: string) {
  const source = Object.entries(moduleSources).find(([path]) =>
    path.endsWith(suffix),
  )?.[1]
  if (!source) throw new Error(`Missing architecture source: ${suffix}`)
  return source
}

describe('M16 motion architecture', () => {
  it('preserves the lightweight Agent entry field without a second backdrop', () => {
    const source = sourceFor('/features/agent/AgentNewView.tsx')

    expect(source).toMatch(/import\s+\{\s*AgentAtlasField\s*\}/)
    expect(source).toContain('<AgentAtlasField />')
    expect(source).not.toContain('AgentEntryBackdrop')
  })

  it('derives workflow decoration from authoritative displayStatus', () => {
    const source = sourceFor('/features/workflow/StepNode.tsx')

    expect(source).toContain('displayStatus')
    // P7：状态动效改由 CSS 的 data-status 驱动（流动边框 / 琥珀呼吸 / 静态），组件内不保存状态
    expect(source).toContain('data-status={displayStatus}')
    expect(source).toContain('NODE_TAB_LABEL[displayStatus]')
    expect(source).not.toMatch(/\buseState\b|\buseOptimistic\b/)
    expect(source).not.toContain('StatusTransition')
  })

  it('uses the pathname only as the outlet transition identity', () => {
    const source = sourceFor('/app/layouts/GlobalShell.tsx')

    expect(source).toMatch(/\buseLocation\b/)
    expect(source).toMatch(/useNavigationContext\(location\.key\)/)
    expect(source).toContain('<RouteTransition locationKey={location.pathname}>')
    expect(source.replace('locationKey={location.pathname}', '')).not.toMatch(/\bpathname\b/)
  })
})
