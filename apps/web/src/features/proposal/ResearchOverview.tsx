import { useState } from 'react'
import { ArrowRight, ArrowUpRight, ChartNoAxesCombined, ChevronDown, FlaskConical, GitCompareArrows, History, Pencil, Pin, Plus, Sparkles } from 'lucide-react'

import { useResearchDraftEdit } from '@/api/researchWorkspace'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import type { ResearchDraft, ResearchField, ResearchExperiment, ResearchExperimentsView } from '@/types/researchWorkspace'
import { researchFieldLabels as fieldNames } from './researchLabels'

const mainFields: ResearchField[] = ['comparison', 'metric', 'open_questions']
const extraFields: ResearchField[] = ['context', 'hypothesis', 'constraints']

type FieldEdit = { field: ResearchField; base: number; text: string; current?: string }

export function ResearchOverview({ cid, draft, archived, onSource, onOpenExperiments }: {
  cid: string; draft: ResearchDraft; archived: boolean
  onSource: (id: string) => void; onOpenExperiments: () => void
}) {
  const mutation = useResearchDraftEdit(cid)
  const [editor, setEditor] = useState<FieldEdit | null>(null)
  const [extraOpen, setExtraOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const recentChange = [...draft.changes].reverse().find(change => change.actor === 'assistant')
  const error = mutation.isError ? '研究摘要未保存。请保留输入后重试。' : null

  function beginEdit(field: ResearchField, text: string) {
    setNotice('')
    mutation.reset()
    if (extraFields.includes(field)) setExtraOpen(true)
    setEditor({ field, base: draft.version, text })
  }

  async function save() {
    if (!editor || mutation.isPending) return
    setNotice('')
    try {
      const view = await mutation.mutateAsync({ base_version: editor.base, values: { [editor.field]: editor.text } })
      const next = view.result ?? view.research
      if (next?.conflicts.includes(editor.field)) {
        setEditor({ ...editor, base: next.version, current: next.fields[editor.field].value })
      } else {
        setEditor(null)
        setNotice('已保存研究摘要。')
      }
    } catch { /* See request feedback below. */ }
  }

  function showField(field: ResearchField) {
    const { value, pinned, source_id, revision } = draft.fields[field]
    const isQuestion = field === 'question'
    return <div className={`ir-summary-field${isQuestion ? ' ir-summary-question' : ''}`} key={field}>
      <div className="ir-field-meta">
        <span>{fieldNames[field]}</span>
        {pinned ? <span className="ir-pinned"><Pin size={12} />由你固定</span> : null}
        {source_id ? <button type="button" className="m3-btn m3-btn--text ir-field-source" aria-label={`查看${fieldNames[field]}的来源消息`} onClick={() => onSource(source_id)}>查看来源 <ArrowUpRight size={12} /></button> : null}
      </div>
      {editor?.field === field ? <form className="ir-field-editor" onSubmit={(event) => { event.preventDefault(); void save() }}>
        <textarea autoFocus aria-label={fieldNames[field]} rows={4} maxLength={2000} value={editor.text}
          onChange={event => setEditor({ ...editor, text: event.target.value })} />
        {editor.current !== undefined ? <div className="ir-inline-alert" role="status"><strong>此项已有新的保存值</strong>
          <p>{editor.current || '尚未填写'}</p><p>你的输入仍在上方。可以覆盖保存，或取消并保留当前值。</p></div>
          : draft.version !== editor.base ? <p className="ir-muted" role="status">研究摘要已有更新，你的输入已保留。</p> : null}
        <div className="ir-actions">
          <button type="submit" className="m3-btn m3-btn--filled" disabled={mutation.isPending}>{editor.current !== undefined ? '覆盖保存' : '保存'}</button>
          <button type="button" className="m3-btn m3-btn--text" disabled={mutation.isPending} onClick={() => { setEditor(null); mutation.reset() }}>取消</button>
        </div>
      </form> : <>
        <div className="ir-field-display">
          <p className={`ir-field-value${!value ? ' is-empty' : ''}`} key={`${field}-${revision}`}>{value || '尚未决定'}</p>
          {!archived ? <div className="ir-field-controls" role="group" aria-label={`${fieldNames[field]}操作`}>
            <button type="button" className={`m3-btn ${isQuestion ? 'm3-btn--tonal' : 'm3-btn--text'}`}
              aria-label={`${value ? '编辑' : '填写'}${fieldNames[field]}`} disabled={!!editor || mutation.isPending} onClick={() => beginEdit(field, value)}>
              <Pencil size={13} /> {value ? '编辑' : '填写'}</button>
            {isQuestion || value || pinned ? <button type="button" className="m3-btn m3-btn--text ir-pin-button" aria-pressed={pinned}
              aria-label={`${pinned ? '解除固定' : '固定'}${fieldNames[field]}`} disabled={!!editor || mutation.isPending} onClick={() => {
                setNotice('')
                mutation.mutate({ base_version: draft.version, pins: { [field]: !pinned } }, {
                  onSuccess: view => setNotice((view.result ?? view.research)?.conflicts.includes(field)
                    ? '此项已有更新，请核对后再试。' : pinned ? '已解除固定。' : '已固定此项。'),
                })
              }}><Pin size={13} /> {pinned ? '解除固定' : '固定'}</button> : null}
          </div> : null}
        </div>
      </>}
    </div>
  }

  return <div className="ir-overview">
    <div className="ir-overview-head">
      <span className="ir-kicker">研究摘要</span><span className="ir-revision">版本 {draft.version}</span>
    </div>
    {showField('question')}
    <div className="ir-summary-list">{mainFields.map(showField)}</div>
    <details className="ir-detail" open={extraOpen} onToggle={event => setExtraOpen(event.currentTarget.open)}>
      <summary>假设、场景与限制 <ChevronDown size={15} /></summary>{extraFields.map(showField)}</details>
    {error ? <ActionFeedback state="submit-error" description={error} /> : null}
    {notice ? <p className="ir-muted" role="status">{notice}</p> : null}
    {draft.suggestions.length > 0 ? <section className="ir-suggestions">
      <h3><Sparkles size={16} /> 待确认的建议</h3>
      {draft.suggestions.slice(-5).reverse().map(suggestion => <div key={suggestion.id} className="ir-suggestion">
        <span>{fieldNames[suggestion.field]}</span><p>{suggestion.value}</p>
        <div className="ir-actions">
          {!archived ? <button type="button" className="m3-btn m3-btn--tonal" disabled={mutation.isPending || !!editor}
            onClick={() => beginEdit(suggestion.field, suggestion.value)}>查看并采纳 <ArrowRight size={14} /></button> : null}
          {suggestion.source_id ? <button type="button" className="m3-btn m3-btn--text" onClick={() => onSource(suggestion.source_id!)}>查看来源 <ArrowUpRight size={14} /></button> : null}
        </div>
      </div>)}
    </section> : null}
    {draft.changes.length > 0 ? <details className="ir-detail ir-history">
      <summary><History size={16} /> {recentChange ? `AI 整理了 ${Object.keys(recentChange.fields).length} 处 · 查看改动` : '摘要变更记录'} <ChevronDown size={15} /></summary>
      {[...draft.changes].reverse().slice(0, 10).map(change => <div className="ir-change" key={change.id}>
        <p><strong>版本 {change.version}</strong> · {change.actor === 'assistant' ? 'AI 整理' : '你修改'}{change.reason ? ` · ${change.reason}` : ''}</p>
        {Object.entries(change.fields).map(([key, diff]) => <div className="ir-change-diff" key={key}>
          <span>{fieldNames[key as ResearchField]}</span><del>{diff?.before || '尚未决定'}</del><ins>{diff?.after || '清空此项'}</ins>
        </div>)}
        {change.actor === 'assistant' && !archived && Object.keys(change.fields).length > 0 ? <button type="button" className="m3-btn m3-btn--text"
          disabled={mutation.isPending || !!editor} onClick={() => mutation.mutate({ base_version: draft.version, change_id: change.id }, {
            onSuccess: view => setNotice((view.result ?? view.research)?.conflicts.length ? '保留了之后修改过的字段。' : '已撤销这次修改。'),
          })}>撤销这次修改</button> : null}
      </div>)}
    </details> : null}
    <button type="button" className="ir-overview-link" onClick={onOpenExperiments}><FlaskConical size={16} /> 查看实验 <ArrowUpRight size={15} /></button>
  </div>
}

export function ResearchExperimentIndex({ view, archived, onExample, onNew, onOpen, onCompare }: {
  view?: ResearchExperimentsView; archived: boolean; onExample: (domain: 'bandit' | 'coverage') => void
  onNew: () => void; onOpen: (id: string) => void; onCompare: () => void
}) {
  return <div className="ir-overview ir-experiment-index">
    <div className="ir-overview-head"><span className="ir-kicker">实验记录</span><span className="ir-revision">{view?.experiments.length ?? 0} 项</span></div>
    {view?.experiments.length ? <ul className="ir-index-list">{[...view.experiments].reverse().map((item: ResearchExperiment) => {
      const version = item.versions.at(-1)!
      const run = version.runs.at(-1)
      const resultAvailable = Boolean(run?.result)
      const action = resultAvailable ? '查看结果' : run ? '查看运行' : '查看方案'
      return <li key={item.id}><button type="button" aria-label={`${action}：${version.spec.title}`} onClick={() => onOpen(item.id)}>
        {resultAvailable ? <ChartNoAxesCombined size={17} aria-hidden="true" /> : <FlaskConical size={17} aria-hidden="true" />}
        <span>{version.spec.title}<small>{action} · 方案 {version.revision}{run ? ` · 尝试 ${run.attempt}` : ''}</small></span><ArrowUpRight size={14} /></button></li>
    })}</ul> : <p className="ir-muted">从讨论提出可检查的方案，或选择一个合成实验开始。</p>}
    <div className="ir-actions">
      {!archived ? <button type="button" className="m3-btn m3-btn--filled" onClick={onNew}><Plus size={16} /> 新建提案</button> : null}
      {(view?.experiments.flatMap(item => item.versions.flatMap(version => version.runs.filter(run => run.result))).length ?? 0) >= 2 ?
        <button type="button" className="m3-btn m3-btn--tonal" onClick={onCompare}><GitCompareArrows size={16} /> 比较结果</button> : null}
    </div>
    {!archived && view?.examples.length ? <section className="ir-index-examples">
      <h3>试跑预设</h3>
      {view.examples.map(item => <button type="button" key={item.id} onClick={() => onExample(item.id)}>
        {item.id === 'bandit' ? '突变环境下的多臂老虎机' : '偏态总体的区间覆盖率'} <ArrowUpRight size={14} />
      </button>)}
    </section> : null}
    {view ? <div className="ir-budget">
      <label>运行预算 <span>{view.budget.attempts} / {view.budget.max_attempts} 次</span>
        <progress value={view.budget.attempts} max={view.budget.max_attempts} aria-label="已使用的实验次数" />
      </label><small>已预留 {view.budget.seconds} / {view.budget.max_seconds} 秒</small>
    </div> : null}
  </div>
}
