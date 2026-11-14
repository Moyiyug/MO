import { useRef, type RefObject } from 'react'
import { useInView } from 'motion/react'
import { WelcomeClosing } from './WelcomeClosing'
import { WelcomeFilmArt } from './WelcomeFilmArt'
import { welcomeScreenProps, type WelcomePageState } from './useWelcomePaging'
import type { WelcomeChapterIndex } from './useWelcomeProgress'

interface WelcomeChaptersProps {
  activeChapter: WelcomeChapterIndex
  containerRef?: RefObject<HTMLDivElement | null>
  page?: WelcomePageState
}
const chapters = [
  { id: 'problem', index: '01', support: 'PROBLEM / BOUNDARY', title: '定义问题', headline: ['每一次发现，', '始于一个好问题。'], description: '从一个模糊的念头开始。梳理目标、范围与未知，让值得探索的问题慢慢浮现。', detail: '让好奇心，有一个清晰的起点。', word: 'WONDER' },
  { id: 'evidence', index: '02', support: 'EVIDENCE / TRACE', title: '追溯证据', headline: ['散落的线索，', '连成新的理解。'], description: '把论文、代码、笔记与实验放在一起。关键结论有据可查，每一次理解都有来处。', detail: '从看见信息，到看见关系。', word: 'CONNECT' },
  { id: 'control', index: '03', support: 'EXECUTION / GATE', title: '受控执行', headline: ['大胆探索，', '从容掌控。'], description: '先形成计划，再由你决定开始。重要动作停下来确认，让研究的节奏始终在你手中。', detail: '向前的每一步，都心中有数。', word: 'INTENTION' },
  { id: 'version', index: '04', support: 'REPORT / VERSION', title: '版本化结论', headline: ['让今天的理解，', '成为明天的起点。'], description: '保留证据、限制和每一版结论。新的发现不断生长，走过的研究路径依然清晰。', detail: '研究会前进，依据不消失。', word: 'EVOLVE' },
] as const

function Chapter({ chapter, index, active, page }: { chapter: typeof chapters[number]; index: number; active: boolean; page?: WelcomePageState }) {
  const ref = useRef<HTMLElement>(null)
  const inView = useInView(ref, { amount: .5 })
  const visible = page ? page.active === index + 1 || page.previous === index + 1 : inView
  return <section ref={ref} id={`welcome-scene-${chapter.id}`} className={`film-chapter film-chapter-${chapter.id}`} data-welcome-chapter={chapter.id} data-visible={visible} data-active={active} {...welcomeScreenProps(page, index + 1)} aria-current={active ? 'step' : undefined} aria-labelledby={`welcome-${chapter.id}-title`}>
    <span className="poster-chapter-number" aria-hidden="true">{chapter.index}</span>
    <div className="film-chapter-watermark" aria-hidden="true">{chapter.word}</div>
    <div className="film-chapter-copy">
      <div className="film-chapter-kicker"><span>{chapter.index}</span><h2 id={`welcome-${chapter.id}-title`}>{chapter.title}</h2></div>
      <p className="film-chapter-headline"><span>{chapter.headline[0]}</span><span>{chapter.headline[1]}</span></p>
      <p className="film-chapter-description">{chapter.description}</p>
      <p className="film-chapter-detail"><i />{chapter.detail}</p>
    </div>
    <div className="film-chapter-visual" aria-hidden="true"><WelcomeFilmArt chapter={index} /></div>
    <footer className="film-chapter-footer"><p className="hidden sm:block">{chapter.support}</p><span>{chapter.index} / 04</span><div aria-hidden="true">{chapters.map(c => <i key={c.id} data-current={c.id === chapter.id} />)}</div></footer>
  </section>
}

export function WelcomeChapters({ activeChapter, containerRef, page }: WelcomeChaptersProps) {
  return <><div ref={containerRef} className="film-chapters">{chapters.map((chapter, index) => <Chapter key={chapter.id} chapter={chapter} index={index} active={activeChapter === index} page={page} />)}</div><WelcomeClosing page={page} /></>
}
