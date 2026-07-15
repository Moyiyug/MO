export const WELCOME_ARTWORK_MANIFEST = [
  { slot: 'problem', baseName: 'welcome-chapter-01-problem', alpha: true },
  { slot: 'evidence', baseName: 'welcome-chapter-02-evidence', alpha: true },
  { slot: 'control', baseName: 'welcome-chapter-03-control', alpha: true },
  { slot: 'version', baseName: 'welcome-chapter-04-version', alpha: true },
  { slot: 'paperGrain', baseName: 'welcome-paper-grain', alpha: false },
  { slot: 'fragmentMask', baseName: 'welcome-fragment-mask', alpha: true },
] as const

export const WELCOME_ASSET_BASE_NAMES = WELCOME_ARTWORK_MANIFEST.map(
  (item) => item.baseName,
)

export interface WelcomeArtwork {
  chapters: readonly [
    string | null,
    string | null,
    string | null,
    string | null,
  ]
  paperGrain: string | null
  fragmentMask: string | null
}

export type WelcomeArtworkModuleMap = Record<string, string>

const bundledArtworkModules = import.meta.glob<string>(
  './assets/*.{webp,png,jpg,jpeg}',
  { eager: true, query: '?url', import: 'default' },
) as WelcomeArtworkModuleMap

const alphaExtensions = ['webp', 'png'] as const
const opaqueExtensions = ['webp', 'png', 'jpg', 'jpeg'] as const

function resolveAsset(
  modules: WelcomeArtworkModuleMap,
  baseName: string,
  extensions: readonly string[],
) {
  const entries = Object.entries(modules).filter(
    ([path]) => !path.toLowerCase().endsWith('-key.png'),
  )

  for (const extension of extensions) {
    const suffix = `/${baseName}.${extension}`.toLowerCase()
    const match = entries.find(([path]) =>
      path.replaceAll('\\', '/').toLowerCase().endsWith(suffix),
    )
    if (match) return match[1]
  }

  return null
}

export function resolveWelcomeArtwork(
  modules: WelcomeArtworkModuleMap = bundledArtworkModules,
): WelcomeArtwork {
  return {
    chapters: [
      resolveAsset(modules, WELCOME_ARTWORK_MANIFEST[0].baseName, alphaExtensions),
      resolveAsset(modules, WELCOME_ARTWORK_MANIFEST[1].baseName, alphaExtensions),
      resolveAsset(modules, WELCOME_ARTWORK_MANIFEST[2].baseName, alphaExtensions),
      resolveAsset(modules, WELCOME_ARTWORK_MANIFEST[3].baseName, alphaExtensions),
    ],
    paperGrain: resolveAsset(
      modules,
      WELCOME_ARTWORK_MANIFEST[4].baseName,
      opaqueExtensions,
    ),
    fragmentMask: resolveAsset(
      modules,
      WELCOME_ARTWORK_MANIFEST[5].baseName,
      alphaExtensions,
    ),
  }
}
