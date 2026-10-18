import { cardText, stripPlaceholders } from '@/lib/cardText'
import { useState } from 'react'

import type { CardField, PaperCard as PaperCardModel, PaperScoutResult } from '@/types'

import { FIELD_LABELS, ROLE_HINT, ROLE_LABEL, fieldOf, paperAnchorId, primaryRole, whySelected } from './paperLabels'

export function PaperCard({ card, result }: { card: PaperCardModel; result: PaperScoutResult }) {
  const role = primaryRole(result, card.paper_key)
  const why = whySelected(result, card.paper_key)
  const abstractOnly = card.fulltext_kind === 'abstract_only' || card.status === 'template'
  const meta = [card.year != null ? String(card.year) : '', card.venue ?? ''].filter(Boolean).join(' · ')
  const numbers = card.key_numbers.filter((item) => item.verified)

  return <article id={paperAnchorId(card.paper_key)} className="mo-mech-card">
    <header className="mo-mech-card-head">
      <h3>
        <span className="mo-mech-badge" title={ROLE_HINT[role]}>{ROLE_LABEL[role]}</span>
        {' '}
        <a href={card.url} target="_blank" rel="noreferrer">{card.title}</a>
      </h3>
      {abstractOnly && <span className="mo-mech-badge" title="只拿到摘要，没读到全文；这篇论文的数字不会放进方法对比表">只读到摘要</span>}
    </header>
    {meta && <p>{meta}</p>}
    {why && <p className="mo-mech-size-note">为什么选它：{why}</p>}
    {FIELD_LABELS.map(([name, label]) => <FieldLine key={name} label={label} field={fieldOf(card, name)} />)}
    {numbers.length > 0 && <table className="mo-paper-numbers">
      <caption className="mo-mech-label">关键数字</caption>
      <thead><tr><th align="left">指标</th><th align="left">数值</th><th align="left">模型</th><th align="left">数据集 / 条件</th></tr></thead>
      <tbody>
        {numbers.map((item) => <tr key={`${item.metric}-${item.setting}`}>
          <td>{item.metric}</td>
          <td>{item.value}</td>
          <td>{item.model || '—'}</td>
          <td>{[item.dataset, item.setting].filter(Boolean).join(' / ') || '论文未说明'}</td>
        </tr>)}
      </tbody>
    </table>}
  </article>
}

/** 'Abstract' / '[Abstract]' → 摘要；空值不显示。 */
function sectionLabel(raw: string | null | undefined): string {
  const name = (raw ?? '').replace(/^[\s[\]（()）]+|[\s[\]（()）]+$/g, '')
  if (!name) return ''
  return name.toLowerCase() === 'abstract' ? '摘要' : name
}

function FieldLine({ label, field }: { label: string; field: CardField | null }) {
  const [open, setOpen] = useState(false)
  if (!field?.verified) return null
  const section = sectionLabel(field.section)
  const text = stripPlaceholders(field.text)
  if (!text) {
    // nothing distilled: show the verified source sentence itself, no placeholder
    return field.quote ? <p>
      <strong className="mo-mech-label">{label}</strong>
      <span className="mo-mech-excerpt">{field.quote}{section ? `（${section}）` : ''}</span>
    </p> : null
  }
  return <p>
    <strong className="mo-mech-label">{label}</strong>
    {cardText(text)}
    <button type="button" aria-expanded={open} onClick={() => setOpen((value) => !value)}>原文</button>
    {open && <span className="mo-mech-excerpt">{field.quote}{section ? `（${section}）` : ''}</span>}
  </p>
}
