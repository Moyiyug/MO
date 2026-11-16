import { useState } from 'react'
import type { StudyVersion } from '@/types/researchWorkspace'

export function ResearchStudyLearning({ version, onAsk, disabled }: {
  version: StudyVersion; onAsk?: (text: string) => void; disabled?: boolean
}) {
  const [prediction, setPrediction] = useState('')
  return <details className="ir-detail">
    <summary>先看懂这次比较</summary>
    <p className="mt-2 text-sm">{version.review.conditions.environment}</p>
    <dl className="ir-key-values">{[version.spec.baseline, version.spec.method].map((id, index) => {
      const method = id ? version.review.methods[id] : undefined
      return <div key={index}><dt>{index ? '尝试的方法' : '比较的起点'}</dt>
        <dd>{method ? `${method.label}：${method.description ?? ''}` : '还需讨论选择哪种方法'}</dd></div>
    })}</dl>
    <p className="text-sm">看什么：{version.review.metric_definition || version.review.metric_label || '先确定判断方法，不预设谁会更好。'}</p>
    <p className="ir-muted">{version.review.conditions.limitation}</p>
    {onAsk ? <div className="mt-3 space-y-2">
      <label className="block text-sm">我的预测（可跳过）
        <textarea className="mt-1 w-full rounded-lg border border-m3-outline-variant bg-m3-surface p-2" rows={2} maxLength={600}
          value={prediction} onChange={event => setPrediction(event.target.value)} placeholder="你觉得会有什么不同？不知道也可以让 AI 先示范。" /></label>
      <button type="button" disabled={disabled} className="m3-btn m3-btn--text" onClick={() => onAsk([
        '本轮先讨论方案，不修改提案。', `方案「${version.spec.title}」。问题：${version.spec.question}`,
        `比较 ${version.spec.baseline ?? '待定'} 与 ${version.spec.method ?? '待定'}。`,
        prediction.trim() ? `我的预测：${prediction.trim()}。请检查我的理解，不要把预测当成实测。`
          : '请用一个小例子示范怎样预测结果，解释主指标，最后让我用一句话试着说明比较的目的。可以跳过，不要直接要求我填写技术参数。',
        '还未执行，不能给出实测结论。',
      ].join('\n'))}>{prediction.trim() ? '带着预测讨论' : '请 AI 示范思考'}</button>
    </div> : null}
  </details>
}
