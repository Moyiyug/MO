import type { PaperScoutResult } from '@/types'

import { PaperCard } from './PaperCard'
import { orderedCards, paperChapterVisible, paperSummary, skippedPaperLine, unavailableSourceNames } from './paperLabels'

export function PaperChapter({ papers }: { papers?: PaperScoutResult | null }) {
  if (!paperChapterVisible(papers) || !papers) return null
  if (papers.status === 'skipped') {
    const line = skippedPaperLine(papers)
    if (!line) return null
    return <section id="report-section-papers" className="mo-report-article-section"><p>{line}</p></section>
  }

  const unavailable = unavailableSourceNames(papers.source_status, papers.cards)
  return <section id="report-section-papers" className="mo-report-article-section mo-mech">
    <p className="mo-report-chapter-number">专题</p>
    <h2>论文怎么说</h2>
    <p>{paperSummary(papers)}</p>
    {unavailable.length > 0 && <p className="mo-mech-note">暂不可用：{unavailable.join('、')}</p>}
    {orderedCards(papers).map((card) => <PaperCard key={card.paper_key} card={card} result={papers} />)}
    {papers.rejected_preview.length > 0 && <details>
      <summary>没选的论文和原因</summary>
      <ul>
        {papers.rejected_preview.map((row, index) => <li key={`${row.reason_code ?? 'reject'}-${index}`}>
          {row.title || '未命名'} — {row.reason_zh || row.reason_code || ''}
        </li>)}
      </ul>
    </details>}
  </section>
}
