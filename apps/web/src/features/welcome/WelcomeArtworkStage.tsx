import type { CSSProperties } from 'react'

import { getArtworkPresentation } from './artworkPresentation'
import type { WelcomeChapterIndex } from './useWelcomeProgress'
import {
  resolveWelcomeArtwork,
  type WelcomeArtwork,
} from './welcomeArtwork'

interface WelcomeArtworkStageProps {
  activeChapter: WelcomeChapterIndex
  artwork?: WelcomeArtwork
  chapterProgress: number
  reducedMotion: boolean
}

const bundledArtwork = resolveWelcomeArtwork()
const chapterIndexes = [0, 1, 2, 3] as const

export function WelcomeArtworkStage({
  activeChapter,
  artwork = bundledArtwork,
  chapterProgress,
  reducedMotion,
}: WelcomeArtworkStageProps) {
  return (
    <div
      className="mo-welcome-artwork-stage pointer-events-none absolute inset-0 overflow-hidden"
      data-reduced-motion={reducedMotion ? 'true' : 'false'}
      data-testid="welcome-artwork-stage"
      aria-hidden="true"
    >
      {artwork.paperGrain ? (
        <img
          className="mo-welcome-artwork-grain"
          src={artwork.paperGrain}
          alt=""
          aria-hidden="true"
          draggable="false"
        />
      ) : null}

      <div className="mo-welcome-cut mo-welcome-cut-ink" />
      <div className="mo-welcome-cut mo-welcome-cut-cobalt" />

      {chapterIndexes.map((chapterIndex) => {
        const source = artwork.chapters[chapterIndex]
        if (!source) return null

        const presentation = getArtworkPresentation({
          chapterProgress,
          activeChapter,
          chapterIndex,
          reducedMotion,
        })
        const style = {
          '--mo-art-opacity': presentation.opacity,
          '--mo-art-x': `${presentation.xPercent}%`,
          '--mo-art-y': `${presentation.yPercent}%`,
          '--mo-art-scale': presentation.scale,
          '--mo-art-rotation': `${presentation.rotationDegrees}deg`,
          '--mo-art-clip': `${presentation.clipPercent}%`,
        } as CSSProperties

        return (
          <div
            key={chapterIndex}
            className="mo-welcome-artwork-plate-frame"
            data-active={presentation.active ? 'true' : 'false'}
            data-chapter={chapterIndex}
            style={style}
          >
            <img
              className="mo-welcome-artwork-plate"
              src={source}
              alt=""
              data-active={presentation.active ? 'true' : 'false'}
              data-testid="welcome-artwork-plate"
              aria-hidden="true"
              draggable="false"
            />
          </div>
        )
      })}

      {artwork.fragmentMask ? (
        <img
          className="mo-welcome-artwork-fragments"
          src={artwork.fragmentMask}
          alt=""
          aria-hidden="true"
          draggable="false"
        />
      ) : null}

      <div className="mo-welcome-registration" aria-hidden="true">
        <span />
        <span />
        <span />
      </div>
    </div>
  )
}
