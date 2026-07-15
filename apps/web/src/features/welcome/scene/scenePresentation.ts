export interface ChapterPresentation {
  opacity: number
  offsetX: number
}

function round(value: number) {
  return Math.round(value * 100) / 100
}

export function getChapterPresentation(
  chapterProgress: number,
  chapter: number,
): ChapterPresentation {
  const progress = Math.min(
    1,
    Math.max(0, Number.isFinite(chapterProgress) ? chapterProgress : 0),
  )
  const distance = Math.abs(progress * 3 - chapter)

  return {
    opacity: round(Math.max(0.08, 1 - distance * 0.72)),
    offsetX: round((chapter - progress * 3) * 0.35),
  }
}
