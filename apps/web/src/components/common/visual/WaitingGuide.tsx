import { BrandLoader } from '@/components/ui/loading'
import { cn } from '@/lib/utils'

export type WaitingGuideVariant = 'planning' | 'executing' | 'reporting' | 'loading'

interface WaitingGuideProps {
  title?: string
  description?: string
  steps?: string[]
  variant?: WaitingGuideVariant
  className?: string
}

const DEFAULT_STEPS: Record<WaitingGuideVariant, string[]> = {
  planning: ['理解研究目标', '拆解调研步骤', '准备候选范围'],
  executing: ['读取仓库资料', '分析代码结构', '整理证据链'],
  reporting: ['汇总研究发现', '组织报告结构', '检查待确认项'],
  loading: ['读取数据', '整理页面', '准备展示'],
}

/**
 * M3 loading state (DESIGN-B §0/§5): a quiet white card with the MO thinking mark, a title,
 * one line of context and the steps as tonal chips. No ornaments, no blueprint corners.
 */
export function WaitingGuide({
  title = '正在处理',
  description = '系统正在推进当前步骤，请稍候。',
  steps,
  variant = 'loading',
  className,
}: WaitingGuideProps) {
  const items = steps ?? DEFAULT_STEPS[variant]

  return (
    <section className={cn('m3-state', className)} role="status" aria-live="polite" data-variant={variant}>
      <BrandLoader size={40} label={title} className="text-m3-primary" />
      <h2 className="m3-state-title">{title}</h2>
      <p className="m3-state-desc">{description}</p>
      <ol className="m3-state-steps" aria-label="进行中的步骤">
        {items.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
    </section>
  )
}
