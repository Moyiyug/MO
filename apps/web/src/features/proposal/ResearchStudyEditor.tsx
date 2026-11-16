import { useState } from 'react'
import { Save } from 'lucide-react'

import type { ResearchExperimentsView, StudyScalar, StudySpec } from '@/types/researchWorkspace'

const domains = { bandit: '多臂老虎机 · 突变环境', coverage: '置信区间 · 偏态样本' } as const
const textKeys = new Set(['metric', 'distribution'])

export function ResearchStudyEditor({ initial, examples, isNew, saving, onSave, onCancel }: {
  initial: StudySpec; examples: ResearchExperimentsView['examples']; isNew: boolean; saving: boolean
  onSave: (spec: StudySpec) => void; onCancel: () => void
}) {
  const [spec, setSpec] = useState(initial)
  const [parameters, setParameters] = useState<Record<string, string>>(() => Object.fromEntries(
    Object.entries(initial.settings).map(([key, value]) => [key, String(value)]),
  ))
  const chosen = examples.find(example => example.id === spec.domain)
  const [suggested, setSuggested] = useState(false)
  const labels = chosen?.review.settings_labels ?? {}
  const options = chosen?.review.choices ?? []
  const keys = [...new Set([...Object.keys(labels), ...Object.keys(parameters)])].filter(key => {
    if (key === 'short_window' || key === 'drift_threshold') return [spec.baseline, spec.method].includes('adaptive_window')
    if (key === 'window') return [spec.baseline, spec.method].some(method => method?.endsWith('_window'))
    if (key === 'bootstrap_resamples') return [spec.baseline, spec.method].includes('percentile_bootstrap')
    return true
  })

  function useRecommendation() {
    if (!chosen) return
    setSpec(current => {
      const candidates = [chosen.spec.baseline, chosen.spec.method].filter(Boolean)
      const baseline = current.baseline || candidates.find(id => id !== current.method)
      const method = current.method || candidates.find(id => id !== baseline)
      return { ...current, baseline, method,
        rationale: current.rationale || `${chosen.spec.rationale ?? ''} 未填写的运行参数采用入门建议，已有设置保持不变。` }
    })
    setParameters(current => Object.fromEntries([...new Set([...Object.keys(chosen.spec.settings), ...Object.keys(current)])]
      .map(key => [key, current[key]?.trim() ? current[key] : String(chosen.spec.settings[key] ?? '')])))
    setSuggested(true)
  }

  return <form className="ir-study-editor" onSubmit={event => {
    event.preventDefault()
    const settings = Object.fromEntries(keys.flatMap<[string, StudyScalar]>(key => {
      const value = parameters[key]?.trim()
      if (!value) return []
      if (textKeys.has(key)) return [[key, value]]
      return Number.isFinite(Number(value)) ? [[key, Number(value)]] : []
    }))
    onSave({ ...spec, title: spec.title.trim(), question: spec.question.trim(), settings })
  }}>
    <label>实验类型<select value={spec.domain} disabled={!isNew || saving} onChange={event => {
      const domain = event.target.value as StudySpec['domain']
      setSpec({ ...spec, domain, method: null, baseline: null }); setParameters({}); setSuggested(false)
    }}>{Object.entries(domains).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
    <label>提案名称<input required value={spec.title} maxLength={180} onChange={event => setSpec({ ...spec, title: event.target.value })} /></label>
    <label>本次要回答的问题<textarea required rows={2} maxLength={800} value={spec.question}
      onChange={event => setSpec({ ...spec, question: event.target.value })} /></label>
    {chosen ? <div className="rounded-xl bg-m3-surface-container-low p-3 text-sm text-m3-on-surface">
      <p>还不熟悉参数？可以先采用小规模合成实验的入门建议，看过结果后再调整。它不代表你的真实数据。</p>
      <button type="button" className="m3-btn m3-btn--tonal mt-2" disabled={saving} onClick={useRecommendation}>补齐入门建议</button>
      {suggested ? <p role="status" className="mt-2 text-m3-on-surface-variant">已补充可用的入门建议，保留你原来的设置。其他待补条件会在方案检查中提示；保存不会直接执行。</p> : null}
    </div> : null}
    <div className="ir-form-pair">
      {(['baseline', 'method'] as const).map(field => <label key={field}>{field === 'baseline' ? '基线' : '待比较方法'}
        <select value={spec[field] || ''} onChange={event => setSpec({ ...spec, [field]: event.target.value || null })}>
          <option value="">待确认</option>
          {spec[field] && !options.some(option => option.id === spec[field]) ? <option value={spec[field]!}>{spec[field]}（待核对）</option> : null}
          {options.map(option => <option key={option.id} value={option.id} disabled={!option.available}>{option.label}{option.available ? '' : '（当前环境不可用）'}</option>)}
        </select>
      </label>)}
    </div>
    <label>运行用途<select value={spec.purpose} onChange={event => setSpec({ ...spec, purpose: event.target.value as StudySpec['purpose'] })}>
      <option value="exploration">探索与调参</option><option value="evaluation">专用评估种子流</option>
    </select></label>
    <details className="ir-detail"><summary>运行参数与依据（可选调整）</summary>
    <fieldset className="ir-parameters"><legend>实验条件</legend>
      <div className="ir-form-pair">
        {keys.map(key => <label key={key}>{labels[key] ?? key}
          {key === 'metric' || key === 'distribution' ? <select value={parameters[key] ?? ''} onChange={event => setParameters({ ...parameters, [key]: event.target.value })}>
            <option value="">待确认</option>
            {key === 'metric' ? <><option value="dynamic_pseudo_regret">动态伪遗憾</option><option value="reward">累计奖励</option></> : <option value="exponential">指数分布</option>}
          </select> : <input type="number" step="any" placeholder="待确认" value={parameters[key] ?? ''}
            onChange={event => setParameters({ ...parameters, [key]: event.target.value })} />}
        </label>)}
      </div>
    </fieldset>
    <label>参数依据<textarea value={spec.rationale ?? ''} rows={2} maxLength={1200} onChange={event => setSpec({ ...spec, rationale: event.target.value })} /></label>
    </details>
    <div className="ir-actions"><button type="submit" className="m3-btn m3-btn--filled" disabled={saving || !spec.title.trim() || !spec.question.trim()}>
      <Save size={15} /> {saving ? '正在保存…' : isNew ? '保存提案' : '保存新版本'}</button>
      <button type="button" className="m3-btn m3-btn--text" disabled={saving} onClick={onCancel}>取消</button>
    </div>
  </form>
}
