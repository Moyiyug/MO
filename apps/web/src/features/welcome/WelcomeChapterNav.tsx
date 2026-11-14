import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Plus, X } from 'lucide-react'

const destinations = [
  ['welcome-opening', '00', '从好奇出发', 'START'],
  ['welcome-scene-problem', '01', '定义问题', 'QUESTION'],
  ['welcome-scene-evidence', '02', '追溯证据', 'CONNECT'],
  ['welcome-scene-control', '03', '受控执行', 'ACT'],
  ['welcome-scene-version', '04', '版本化结论', 'EVOLVE'],
  ['welcome-ending', '05', '开启下一程', 'EXPLORE'],
] as const

export function WelcomeChapterNav() {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const nav = useRef<HTMLElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const root = nav.current?.closest('main')
    if (!root || typeof IntersectionObserver === 'undefined') return
    const ratios = new Map<Element, number>()
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => ratios.set(entry.target, entry.intersectionRatio))
      const current = [...ratios.entries()].sort((a, b) => b[1] - a[1])[0]
      if (current && current[1] > 0) {
        const index = destinations.findIndex(([id]) => id === current[0].id)
        if (index >= 0) setActive(index)
      }
    }, { root, threshold: [0, .25, .5, .75, 1] })
    destinations.forEach(([id]) => { const target = root.querySelector(`#${id}`); if (target) observer.observe(target) })
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    if (!open) return
    const key = (event: KeyboardEvent) => { if (event.key === 'Escape') { setOpen(false); button.current?.focus() } }
    const outside = (event: PointerEvent) => { if (!nav.current?.contains(event.target as Node)) setOpen(false) }
    document.addEventListener('keydown', key)
    document.addEventListener('pointerdown', outside)
    return () => { document.removeEventListener('keydown', key); document.removeEventListener('pointerdown', outside) }
  }, [open])
  return <nav ref={nav} className="poster-nav" aria-label="欢迎页章节">
    <button ref={button} type="button" className="poster-nav-trigger" aria-expanded={open} aria-controls="welcome-chapter-menu" onClick={() => setOpen(value => !value)}><span>{destinations[active][1]} / 探索目录</span>{open ? <X size={18} /> : <Plus size={18} />}</button>
    {open && <div id="welcome-chapter-menu" className="poster-nav-panel"><div className="poster-nav-heading"><span>RESEARCH<br />IN MOTION.</span><small>选择你的下一站 ↘</small></div>{destinations.map(([id, number, label, word], index) => <a key={id} href={`#${id}`} aria-current={active === index ? 'location' : undefined} onClick={() => setOpen(false)}><span>{number}</span><strong>{label}</strong><small>{word}</small><ArrowUpRight size={17} aria-hidden="true" /></a>)}</div>}
  </nav>
}
