import { FileSignature } from 'lucide-react'

import { ActionFeedback } from '@/components/common/ActionFeedback'
import type { ResearchContract } from '@/types/proposal'

import { LIST_FIELDS, type useContractEditor } from './useContractEditor'

export function ContractEditor({ contract, editor, busy, compact, draftNotice, mainAction }: {
  contract: ResearchContract
  editor: ReturnType<typeof useContractEditor>
  busy: boolean
  compact?: boolean
  draftNotice?: string
  mainAction?: boolean
}) {
  const fields = compact ? LIST_FIELDS.filter(f => f.key === 'scope' || f.key === 'success_criteria' || f.key === 'assumptions') : LIST_FIELDS
  const title = editor.dirty || draftNotice ? '研究契约草稿' : '研究契约'
  return (
    <section className="mo-pr-section mo-pr-contract" aria-label={title}>
      <h3><FileSignature aria-hidden="true" />{title}</h3>
      <p>{contract.version ? `最近冻结版本 v${contract.version}。` : '尚未冻结版本。'} {editor.dirty ? '当前文字仍有未保存的修改。' : '当前显示服务端契约文字。'}</p>
      {draftNotice ? <p>{draftNotice}</p> : null}
      {editor.saving ? <ActionFeedback state="pending" title="正在保存契约" /> : null}
      {editor.write === 'saved' ? <ActionFeedback state="success" title="已核对保存的契约文字"
        description={editor.dirty ? '提交之后的编辑仍保留在下方。' : undefined} /> : null}
      {editor.write === 'failed' ? <ActionFeedback state="submit-error" title="契约未能保存" description="已保留草稿，请核对字段后重试。" /> : null}
      {editor.conflict ? <ActionFeedback state="conflict" description="服务端契约可能已变更。载入最新契约会替换本地草稿。"
        action={<button type="button" className="m3-btn m3-btn--outlined" disabled={editor.read === 'loading' || editor.saving} onClick={() => void editor.load()}>载入最新契约</button>} /> : null}
      {editor.unknown ? <ActionFeedback state="unknown" description="保存结果暂时无法确认，草稿已保留。"
        action={<button type="button" className="m3-btn m3-btn--outlined" disabled={editor.read === 'loading'} onClick={() => void editor.load(true)}>核对保存结果</button>} /> : null}
      {editor.write === 'unmatched' ? <ActionFeedback state="unknown" description="服务端当前文字尚未反映该次保存。草稿仍可编辑。" /> : null}
      {editor.read === 'loading' ? <ActionFeedback state="loading" title="正在读取最新契约" /> : null}
      {editor.read === 'failed' ? <ActionFeedback state="read-error" description="无法载入最新契约，草稿已保留。" /> : null}
      <label className="mo-pr-field">
        <span>研究问题</span>
        <textarea aria-label="研究问题" rows={3} maxLength={400} value={editor.text.research_question} disabled={editor.read === 'loading'}
          onChange={event => editor.change('research_question', event.target.value)} />
      </label>
      {fields.map(field => (
        <label key={field.key} className="mo-pr-field">
          <span>{field.label}<small>每行一条</small></span>
          <textarea aria-label={field.label} rows={Math.min(5, Math.max(2, editor.text[field.key].split('\n').length))}
            value={editor.text[field.key]} disabled={editor.read === 'loading'} onChange={event => editor.change(field.key, event.target.value)} />
        </label>
      ))}
      <button type="button" className={`m3-btn ${mainAction ? 'm3-btn--filled' : 'm3-btn--outlined'}`}
        disabled={busy || !editor.dirty || editor.blocked} onClick={() => void editor.save()}>保存契约</button>
    </section>
  )
}
