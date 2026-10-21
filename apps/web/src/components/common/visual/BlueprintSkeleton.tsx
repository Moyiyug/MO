import { cn } from '@/lib/utils'
import { OrnamentLayer } from './OrnamentLayer'

interface BlueprintSkeletonProps {
  lines?: number
  className?: string
}

export function BlueprintSkeleton({ lines = 4, className }: BlueprintSkeletonProps) {
  return (
    <div
      className={cn(
        'mo-ornament-host mo-blueprint-panel space-y-3 p-5',
        className,
      )}
      role="status"
      aria-live="polite"
    >
      <OrnamentLayer
        variant="spark-field"
        placement="top-right"
        density="low"
        tone="slate"
        motion="float"
      />
      <div className="mo-ornament-content space-y-3">
        {Array.from({ length: lines }).map((_, index) => (
          <div
            key={index}
            className="h-3 rounded-sm border border-m3-info-line/60 bg-gradient-to-r from-m3-primary-selected via-white/70 to-m3-primary-selected"
            style={{ width: `${92 - index * 9}%` }}
          />
        ))}
      </div>
      <span className="sr-only">加载中</span>
    </div>
  )
}
