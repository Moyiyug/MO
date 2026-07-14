import { OrnamentLayer } from './OrnamentLayer'
import type { OrnamentScene, OrnamentTone, OrnamentMotion, OrnamentVariant } from './ornamentTypes'

interface PageOrnamentItem {
  variant: OrnamentVariant
  className: string
  tone?: OrnamentTone
  motion?: OrnamentMotion
  size?: 'sm' | 'md' | 'lg' | 'xl' | 'page'
}

const SCENE_ORNAMENTS: Record<OrnamentScene, PageOrnamentItem[]> = {
  workflow: [
    { variant: 'hand', size: 'xl', tone: 'blue', motion: 'float', className: 'absolute left-[1%] top-[12%] opacity-32 hidden xl:flex' },
    { variant: 'halo', size: 'lg', tone: 'amber', motion: 'pulse', className: 'absolute right-[1%] top-[14%] opacity-24 hidden xl:flex' },
    { variant: 'bird', size: 'lg', tone: 'slate', motion: 'float', className: 'absolute left-[6%] bottom-[10%] opacity-20 hidden xl:flex' },
    { variant: 'star', size: 'md', tone: 'blue', motion: 'pulse', className: 'absolute right-[6%] bottom-[8%] opacity-20 hidden xl:flex' },
  ],
  report: [
    { variant: 'wing', size: 'xl', tone: 'blue', motion: 'float', className: 'absolute right-[1%] top-[12%] opacity-26 hidden xl:flex' },
    { variant: 'completion-bloom', size: 'lg', tone: 'green', motion: 'settle', className: 'absolute left-[3%] bottom-[12%] opacity-22 hidden xl:flex' },
    { variant: 'star', size: 'md', tone: 'violet', motion: 'pulse', className: 'absolute right-[10%] bottom-[8%] opacity-18 hidden xl:flex' },
  ],
  'task-create': [
    { variant: 'hand', size: 'xl', tone: 'blue', motion: 'float', className: 'absolute left-[1%] bottom-[12%] opacity-26 hidden xl:flex' },
    { variant: 'halo', size: 'lg', tone: 'amber', motion: 'pulse', className: 'absolute right-[2%] top-[10%] opacity-20 hidden xl:flex' },
    { variant: 'bird', size: 'md', tone: 'slate', motion: 'float', className: 'absolute right-[10%] bottom-[8%] opacity-20 hidden xl:flex' },
  ],
  'plan-review': [
    { variant: 'route', size: 'xl', tone: 'blue', motion: 'draw', className: 'absolute right-[1%] top-[12%] opacity-22 hidden xl:flex' },
    { variant: 'halo', size: 'md', tone: 'amber', motion: 'pulse', className: 'absolute left-[3%] bottom-[10%] opacity-18 hidden xl:flex' },
    { variant: 'star', size: 'lg', tone: 'blue', motion: 'float', className: 'absolute right-[8%] bottom-[10%] opacity-16 hidden xl:flex' },
  ],
  comparison: [
    { variant: 'constellation', size: 'xl', tone: 'blue', motion: 'float', className: 'absolute right-[1%] top-[12%] opacity-20 hidden xl:flex' },
    { variant: 'star', size: 'lg', tone: 'violet', motion: 'pulse', className: 'absolute left-[3%] bottom-[10%] opacity-18 hidden xl:flex' },
  ],
  history: [
    { variant: 'manuscript', size: 'xl', tone: 'slate', motion: 'float', className: 'absolute right-[2%] top-[12%] opacity-18 hidden xl:flex' },
    { variant: 'spark', size: 'lg', tone: 'blue', motion: 'drift', className: 'absolute left-[4%] bottom-[10%] opacity-16 hidden xl:flex' },
  ],
}

export function PageOrnamentField({ scene }: { scene: OrnamentScene }) {
  const items = SCENE_ORNAMENTS[scene] ?? []

  return (
    <div className="mo-page-ornament-field" aria-hidden="true">
      {items.map((item, index) => (
        <OrnamentLayer
          key={`${item.variant}-${index}`}
          variant={item.variant}
          placement="center"
          density="low"
          tone={item.tone ?? 'blue'}
          size={item.size ?? 'lg'}
          motion={item.motion ?? 'none'}
          className={item.className}
        />
      ))}
    </div>
  )
}
