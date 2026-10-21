import { WORKFLOW_INTERACTIVE_GUIDE } from '@/lib/uiCopy'

import { OrnamentLayer } from './OrnamentLayer'
import type { OrnamentVariant } from './ornamentTypes'

export interface InteractiveWaitingGuideProps {
  title: string
  description?: string
  currentStep?: string
  nextStep?: string
  tone?: 'blue' | 'amber' | 'green'
  ornament?: OrnamentVariant
  labelCurrentStep?: string
  labelNextStep?: string
}

export function InteractiveWaitingGuide({
  title,
  description,
  currentStep,
  nextStep,
  tone = 'blue',
  ornament = 'hand',
  labelCurrentStep = WORKFLOW_INTERACTIVE_GUIDE.labelCurrentStep,
  labelNextStep = WORKFLOW_INTERACTIVE_GUIDE.labelNextStep,
}: InteractiveWaitingGuideProps) {
  return (
    <div className="mo-ornament-host mo-blueprint-panel rounded-xl border p-4">
      <OrnamentLayer
        variant={ornament}
        placement="top-right"
        size="md"
        tone={tone}
        motion={tone === 'amber' ? 'pulse' : 'float'}
        density="low"
      />
      <div className="mo-ornament-content space-y-3">
        <div>
          <p className="text-sm font-semibold">{title}</p>
          {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
        </div>
        {currentStep && (
          <div className="rounded-md border bg-m3-primary-selected px-3 py-2 text-sm text-m3-on-primary-container">
            {labelCurrentStep}{currentStep}
          </div>
        )}
        {nextStep && (
          <p className="text-xs text-muted-foreground">{labelNextStep}{nextStep}</p>
        )}
      </div>
    </div>
  )
}
