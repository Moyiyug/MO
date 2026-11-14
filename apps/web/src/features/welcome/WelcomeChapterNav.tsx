import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Plus, X } from 'lucide-react'
import { welcomeScreenIds } from './useWelcomePaging'

const destinations = [
  ['00', '从好奇出发', 'START'],
  ['01', '定义问题', 'QUESTION'],
  ['02', '追溯证据', 'CONNECT'],
  ['03', '受控执行', 'ACT'],
  ['04', '版本化结论', 'EVOLVE'],
  ['05', '开启下一程', 'EXPLORE'],
] as const

export function WelcomeChapterNav({ active, onNavigate, moving }: { active: number; onNavigate: (index: number) => void; moving: boolean }) {
  const [open, setOpen] = useState(false)
  const nav = useRef<HTMLElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setOpen(false); button.current?.focus() }
    }
    const outside = (event: PointerEvent) => {
      if (!nav.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', key)
    document.addEventListener('pointerdown', outside)
    return () => {
      document.removeEventListener('keydown', key)
      document.removeEventListener('pointerdown', outside)
    }
  }, [open])
  return <nav ref={nav} className="poster-nav" aria-label="欢迎页章节">
    <button ref={button} type="button" className="poster-nav-trigger" aria-expanded={open} aria-controls="welcome-chapter-menu" onClick={() => setOpen(value => !value)}>
      <span>{destinations[active][0]} / 探索目录</span>{open ? <X size={18} /> : <Plus size={18} />}
    </button>
    {open && <div id="welcome-chapter-menu" className="poster-nav-panel">
      <div className="poster-nav-heading"><span>RESEARCH<br />IN MOTION.</span><small>选择你的下一站 ↘</small></div>
      {destinations.map(([number, label, word], index) => <a key={number} href={`#${welcomeScreenIds[index]}`} aria-current={active === index ? 'location' : undefined} aria-disabled={moving || undefined} onClick={event => {
        event.preventDefault()
        if (moving) return
        onNavigate(index)
        setOpen(false)
        button.current?.focus()
      }}>
        <span>{number}</span><strong>{label}</strong><small>{word}</small><ArrowUpRight size={17} aria-hidden="true" />
      </a>)}
    </div>}
  </nav>
}
