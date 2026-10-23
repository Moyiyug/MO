import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { COMPARISON_DIMENSION_COPY } from '@/lib/uiCopy'
import { isRubricValid, rubricWeightsSum } from '@/types/plan'

interface RubricEditorProps {
  weights: Record<string, number>
  editable: boolean
  onChange: (key: string, value: number) => void
}

export function RubricEditor({ weights, editable, onChange }: RubricEditorProps) {
  const total = rubricWeightsSum(weights)
  const valid = isRubricValid(weights)
  return (
    <section aria-labelledby="rubric-title">
      <h2 id="rubric-title" className="text-base font-semibold">报告评分权重</h2>
      <p className={valid ? 'text-sm text-m3-ok' : 'text-sm text-m3-on-warn'}>
        当前总和 {total.toFixed(2)}，按相对重要性填写即可，提交时自动归一化。
      </p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        {Object.entries(weights).map(([key, value]) => (
          <div key={key} className="space-y-1">
            <Label htmlFor={`rubric-${key}`}>
              {COMPARISON_DIMENSION_COPY[key]?.label ?? key}
            </Label>
            <Input
              id={`rubric-${key}`}
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={value}
              disabled={!editable}
              onChange={(event) => onChange(key, Number(event.target.value) || 0)}
            />
          </div>
        ))}
      </div>
    </section>
  )
}
