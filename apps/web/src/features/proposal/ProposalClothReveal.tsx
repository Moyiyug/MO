import { useEffect, useState, type ReactNode } from 'react'

type Phase = 'cover' | 'open' | 'done'

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** 右下→左上掀布一次；prefers-reduced-motion 时仅淡入内容。 */
export function ProposalClothReveal({ children }: { children: ReactNode }) {
  const [phase, setPhase] = useState<Phase>(() => (prefersReducedMotion() ? 'done' : 'cover'))
  useEffect(() => {
    if (prefersReducedMotion()) return
    const id = requestAnimationFrame(() => setPhase('open'))
    const t = window.setTimeout(() => setPhase('done'), 600)
    return () => {
      cancelAnimationFrame(id)
      clearTimeout(t)
    }
  }, [])
  return (
    <div className="mo-pr-cloth-root" data-reveal="cloth" data-phase={phase}>
      {children}
      {phase !== 'done' ? <div className="mo-pr-cloth" aria-hidden="true" /> : null}
    </div>
  )
}
