import { describe, expect, it } from 'vitest'

import viteConfigSource from '../../../vite.config.ts?raw'

const workbenchModules = import.meta.glob<string>(
  [
    '../../app/layouts/**/*.{ts,tsx}',
    '../agent/**/*.{ts,tsx}',
    '../tasks/**/*.{ts,tsx}',
    '../plan/**/*.{ts,tsx}',
    '../workflow/**/*.{ts,tsx}',
    '../research-artifacts/**/*.{ts,tsx}',
    '../evidence/**/*.{ts,tsx}',
    '../comparison/**/*.{ts,tsx}',
    '../report/**/*.{ts,tsx}',
  ],
  { eager: true, query: '?raw', import: 'default' },
)

function productionWorkbenchSource() {
  return Object.entries(workbenchModules)
    .filter(([path]) => !/\.(test|spec)\./.test(path))
    .map(([path, source]) => `// ${path}\n${source}`)
    .join('\n')
}

describe('Welcome bundle boundary', () => {
  it('keeps WebGL imports and the Welcome scene out of all workbench modules', () => {
    const source = productionWorkbenchSource()

    expect(source).not.toMatch(
      /from\s+['"](?:three|@react-three\/(?:fiber|drei))['"]/,
    )
    expect(source).not.toMatch(/<Canvas\b/)
    expect(source).not.toMatch(/\brequestAnimationFrame\s*\(/)
    expect(source).not.toMatch(/welcome\/scene|WelcomeScene/)
  })

  it('uses bounded Welcome-only vendor groups without weakening the warning limit', () => {
    expect(viteConfigSource).toContain('codeSplitting')
    expect(viteConfigSource).toContain("name: 'welcome-three'")
    expect(viteConfigSource).toContain("name: 'welcome-r3f'")
    expect(viteConfigSource).toMatch(/maxSize:\s*400_000/)
    expect(viteConfigSource).not.toContain('chunkSizeWarningLimit')
  })
})
