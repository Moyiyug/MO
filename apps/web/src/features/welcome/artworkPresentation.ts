import type { WelcomeChapterIndex } from './useWelcomeProgress'

export interface ArtworkPresentation {
  active: boolean
  opacity: number
  xPercent: number
  yPercent: number
  scale: number
  rotationDegrees: number
  clipPercent: number
}

interface ArtworkPresentationInput {
  chapterProgress: number
  activeChapter: WelcomeChapterIndex
  chapterIndex: WelcomeChapterIndex
  reducedMotion: boolean
}

export function getArtworkPresentation(
  input: ArtworkPresentationInput,
): ArtworkPresentation {
  const progress = Number.isFinite(input.chapterProgress)
    ? Math.min(1, Math.max(0, input.chapterProgress))
    : 0
  const distance = input.chapterIndex - input.activeChapter
  const active = distance === 0

  if (input.reducedMotion) {
    return {
      active,
      opacity: active ? 1 : 0,
      xPercent: 0,
      yPercent: 0,
      scale: 1,
      rotationDegrees: 0,
      clipPercent: 0,
    }
  }

  if (Math.abs(distance) > 1) {
    return {
      active: false,
      opacity: 0,
      xPercent: distance * 14,
      yPercent: 0,
      scale: 0.96,
      rotationDegrees: distance * 2,
      clipPercent: 28,
    }
  }

  const localOffset = progress * 3 - input.chapterIndex
  const direction = input.chapterIndex % 2 === 0 ? 1 : -1

  return {
    active,
    opacity: active ? 0.88 : 0.1,
    xPercent: active ? localOffset * -7 : distance * 14,
    yPercent: active ? Math.abs(localOffset) * 2.5 : 1.5,
    scale: active
      ? 1.04 - Math.min(0.03, Math.abs(localOffset) * 0.02)
      : 0.96,
    rotationDegrees: active ? direction * 0.8 : distance * 2,
    clipPercent: active ? Math.min(8, Math.abs(localOffset) * 8) : 28,
  }
}
