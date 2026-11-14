import { useRef, type PointerEvent } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRight, Sparkles } from 'lucide-react'
import { motion, useInView, useMotionValue, useSpring, useTransform } from 'motion/react'

import { routePaths } from '@/app/routePaths'
import { useMotionSafe } from '@/components/common/visual/useMotionSafe'
import closingSculpture from '@/assets/welcome/closing-sculpture.png'
import './welcome-closing.css'
import { welcomeScreenProps, type WelcomePageState } from './useWelcomePaging'

export function WelcomeClosing({ page }: { page?: WelcomePageState }) {
  const section = useRef<HTMLElement>(null)
  const inView = useInView(section, { amount: 0.25 })
  const visible = page ? page.active === 5 || page.previous === 5 : inView
  const { prefersReducedMotion } = useMotionSafe()
  const x = useMotionValue(0)
  const y = useMotionValue(0)
  const smoothX = useSpring(x, { stiffness: 70, damping: 22 })
  const smoothY = useSpring(y, { stiffness: 70, damping: 22 })
  const rotateX = useTransform(smoothY, [-1, 1], [5, -5])
  const rotateY = useTransform(smoothX, [-1, 1], [-7, 7])
  const translateX = useTransform(smoothX, [-1, 1], [-12, 12])
  const translateY = useTransform(smoothY, [-1, 1], [-8, 8])

  function move(event: PointerEvent<HTMLElement>) {
    if (prefersReducedMotion || event.pointerType !== 'mouse' || !visible) return
    const bounds = event.currentTarget.getBoundingClientRect()
    x.set(((event.clientX - bounds.left) / bounds.width - 0.5) * 2)
    y.set(((event.clientY - bounds.top) / bounds.height - 0.5) * 2)
  }

  return <section ref={section} id="welcome-ending" className="mo-welcome-final mo-grain wc-scene"
    {...welcomeScreenProps(page, 5)}
    aria-labelledby="welcome-final-title" data-visible={visible} data-reduced={!!prefersReducedMotion}
    onPointerMove={move} onPointerLeave={() => { x.set(0); y.set(0) }}>
    <div className="wc-aurora" aria-hidden="true" />
    <div className="mo-welcome-final-art" aria-hidden="true">
      <div className="wc-art-enter">
        <div className="wc-halo" />
        <div className="wc-orbit wc-orbit-one"><i /></div>
        <div className="wc-orbit wc-orbit-two"><i /></div>
        <motion.div className="wc-parallax" style={prefersReducedMotion ? undefined : { rotateX, rotateY, x: translateX, y: translateY }}>
          <img className="wc-sculpture" src={closingSculpture} alt="" width="1024" height="1024" loading="lazy" decoding="async" />
          <span className="wc-note wc-note-top"><i />一个好问题</span>
          <span className="wc-note wc-note-bottom"><Sparkles size={14} />一种新可能</span>
        </motion.div>
        <span className="wc-star wc-star-one">✦</span><span className="wc-star wc-star-two">✦</span>
      </div>
    </div>
    <p className="mo-welcome-coordinate wc-eyebrow"><span aria-hidden="true" />好奇心，准备就绪</p>
    <h2 id="welcome-final-title"><span>探索可以<span className="wc-open">开放</span>，</span><span>执行必须有<span className="wc-boundary">边界</span>。</span></h2>
    <p className="wc-description">让灵感自由生长，让每一步都有依据。</p>
    <div className="mo-welcome-actions">
      <Link className="mo-welcome-action-primary" to={routePaths.agent.new()}>打开 Agent 工作台<ArrowUpRight size={18} aria-hidden="true" /></Link>
      <Link className="mo-welcome-action-secondary" to={routePaths.tasks.new()}>创建固定研究任务</Link>
    </div>
    <div className="wc-footer" aria-hidden="true"><span>从一个问题，到新的发现</span><div><span>01 提问</span><i /><span>02 求证</span><i /><span>03 推进</span></div><span>MO / 下一程</span></div>
  </section>
}
