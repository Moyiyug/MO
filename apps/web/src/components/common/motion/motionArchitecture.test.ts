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
  it('keeps Three, Canvas, and persistent animation frames out of workbenches', () => {
    const source = Object.entries(moduleSources)
      .filter(([path]) => path.includes('/features/'))
      .filter(([path]) => !/\.(test|spec)\./.test(path))
      .map(([path, contents]) => `// ${path}\n${contents}`)
      .join('\n')

    expect(source).not.toMatch(
      /from\s+['"](?:three|@react-three\/(?:fiber|drei))['"]/,
    )
    expect(source).not.toMatch(/<Canvas\b/)
    expect(source).not.toMatch(/\brequestAnimationFrame\s*\(/)
  })

  it('preserves the lightweight Agent entry field without a second backdrop', () => {
    const source = sourceFor('/features/agent/AgentNewView.tsx')

    expect(source).toMatch(/import\s+\{\s*AgentAtlasField\s*\}/)
    expect(source).toContain('<AgentAtlasField />')
    expect(source).not.toContain('AgentEntryBackdrop')
  })

  it('derives workflow decoration from authoritative displayStatus', () => {
    const source = sourceFor('/features/workflow/StepNode.tsx')

    expect(source).toContain('displayStatus')
    expect(source).toContain('motion="draw"')
    expect(source).toContain('motion="pulse"')
    expect(source).toContain('motion="settle"')
    expect(source).not.toMatch(/\buseState\b|\buseOptimistic\b/)
    expect(source).not.toContain('StatusTransition')
  })

  it('keys outlet motion by location.key without pathname modes', () => {
    const source = sourceFor('/app/layouts/GlobalShell.tsx')

    expect(source).toMatch(/\buseLocation\b/)
    expect(source).toMatch(/location\.key/)
    expect(source).toContain('<RouteTransition')
    expect(source).not.toMatch(/location\.pathname|\bpathname\b/)
  })
})
