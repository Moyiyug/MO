import { useRef } from 'react'
import { ArrowDown, ArrowUpRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { motion, useInView } from 'motion/react'
import { routePaths } from '@/app/routePaths'
import { MoLockup } from '@/components/brand/MoLogo'
import { useMotionSafe } from '@/components/common/visual/useMotionSafe'
import heroArt from '@/assets/welcome/film-gateway.png'
import { WelcomeChapters } from './WelcomeChapters'
import { WelcomeChapterNav } from './WelcomeChapterNav'
import { WelcomeSceneBoundary, type WelcomeSceneComponent } from './WelcomeSceneBoundary'
import { useWelcomeProgress } from './useWelcomeProgress'
import './welcome-film.css'
import './welcome-poster.css'

export function WelcomeView({ Scene }: { Scene?: WelcomeSceneComponent }) {
  const hero = useRef<HTMLElement>(null)
  const chapters = useRef<HTMLDivElement>(null)
  const visible = useInView(hero, { amount: .25 })
  const { prefersReducedMotion } = useMotionSafe()
  const { activeChapter, progress } = useWelcomeProgress(chapters, !!prefersReducedMotion)
  return <div className="mo-welcome welcome-cinema welcome-poster">
    <WelcomeChapterNav />
    {Scene && <WelcomeSceneBoundary Scene={Scene} activeChapter={activeChapter} chapterProgress={progress} staticOnly={!!prefersReducedMotion} />}
    <section ref={hero} id="welcome-opening" className="film-hero" data-visible={visible} aria-labelledby="welcome-title">
      <header className="film-masthead"><MoLockup title="MO" /><span>CURIOSITY / WITH EVIDENCE</span><span>好奇 / 有据 / 向前</span></header>
      <div className="poster-hero-field" aria-hidden="true"><span>RE:<br />SEARCH</span><i /></div>
      <div className="poster-hero-coordinate" aria-hidden="true">MO / 00 — A NEW PERSPECTIVE</div>
      <div className="film-hero-lines" aria-hidden="true"><i /><i /><i /></div>
      <div className="film-hero-copy">
        <p className="film-eyebrow"><span />你的研究，从这里开始</p>
        <h1 id="welcome-title"><span className="film-title-line">把好奇，</span><span className="film-title-line film-title-accent">变成发现。</span></h1>
        <p className="film-hero-description">读懂代码，连接证据。<br />让一个问题，走向有依据的研究结果。</p>
        <div className="film-actions"><Link className="film-primary" to={routePaths.agent.new()}>开始 Agent 对话<ArrowUpRight size={18} aria-hidden="true" /></Link><Link className="film-secondary" to={routePaths.tasks.new()}>新建研究任务</Link></div>
      </div>
      <div className="film-hero-art" aria-hidden="true"><div className="film-art-disc" /><div className="film-art-orbit" /><motion.img src={heroArt} alt="" width="1024" height="1024" fetchPriority="high" initial={false} animate={visible && !prefersReducedMotion ? { y: [0, -14, 0], rotate: [-2, 1, -2] } : { y: 0, rotate: 0 }} transition={{ duration: 10, repeat: Infinity, ease: 'easeInOut' }} /><span className="film-art-label"><i />A NEW PERSPECTIVE</span></div>
      <footer className="film-hero-footer"><a href="#welcome-problem-title" aria-label="下一章：定义问题"><ArrowDown size={16} />向下探索</a><span>从灵感到依据，从理解到行动</span><span>MO — RESEARCH, REIMAGINED.</span></footer>
      <div className="poster-ticker" aria-hidden="true"><div>{[0, 1].map(key => <span key={key}>QUESTION <i>↗</i> CONNECT <i>↗</i> VERIFY <i>↗</i> EVOLVE <i>↗</i> </span>)}</div></div>
    </section>
    <WelcomeChapters activeChapter={activeChapter} containerRef={chapters} />
  </div>
}
