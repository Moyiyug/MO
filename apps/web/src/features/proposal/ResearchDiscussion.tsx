import { useRef, useState, type RefObject } from 'react'
import { ArrowRight, ArrowUpRight, BookOpen, ChevronDown, FlaskConical, GitCompareArrows, Plus, Sparkles } from 'lucide-react'

import researchArt from '@/assets/art/research-workspace.webp'
import { studyError, useResearchGuide, useStudyAction } from '@/api/researchWorkspace'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { StudySpec, ResearchExperimentsView } from '@/types/researchWorkspace'
import { ResearchComparison } from './ResearchResult'
import { ResearchStudyEditor } from './ResearchStudyEditor'

export function ResearchGuideDialog({ cid, topic, onClose }: {
  cid: string; topic: string; onClose: () => void
}) {
  const guide = useResearchGuide(cid, topic)
  const origin = useRef<HTMLElement | null>(null)
  const [picked, setPicked] = useState<number | null>(null)
  const prediction = guide.data?.prediction
  return <Dialog open onOpenChange={isOpen => { if (!isOpen) onClose() }}>
    <DialogContent className="ir-dialog" returnFocusRef={origin} onOpenAutoFocus={() => {
      if (document.activeElement instanceof HTMLElement) origin.current = document.activeElement
    }}>
      <DialogTitle className="ir-guide-title"><BookOpen size={20} aria-hidden="true" />{guide.data?.title ?? '内置方法说明'}</DialogTitle>
      <DialogDescription>{guide.data ? '来自 MO 内置实验的评估和方法实现。' : '查看开题讲解所依据的方法。'}</DialogDescription>
      {guide.isPending ? <ActionFeedback state="loading" title="正在读取方法说明" /> : null}
      {guide.isError ? <ActionFeedback state="read-error" description="方法说明读取失败。"
        action={<button type="button" className="m3-btn m3-btn--text" onClick={() => void guide.refetch()}>重试</button>} /> : null}
      {guide.data ? <div className="ir-guide-body">
        <p>{guide.data.definition}</p>
        <details className="ir-detail"><summary>看一个例子 <ChevronDown size={15} aria-hidden="true" /></summary><p>{guide.data.example}</p></details>
        {prediction ? <details className="ir-detail">
          <summary>预测一下（可选） <ChevronDown size={15} aria-hidden="true" /></summary>
          <p>{prediction.question}</p>
          <div className="ir-actions" role="group" aria-label="预测选项">{prediction.choices.map((choice, index) => (
            <button key={choice} type="button" aria-pressed={picked === index}
              className={`m3-btn ${picked === index ? 'm3-btn--tonal' : 'm3-btn--outlined'}`}
              onClick={() => setPicked(index)}>{choice}</button>
          ))}</div>
          {picked !== null ? <p className="ir-limitation" role="status"><strong>{picked === prediction.answer ? '答对了。' : '看看这个区别。'}</strong> {prediction.feedback}</p> : null}
        </details> : null}
        <p className="ir-muted">实现依据 <code>{guide.data.source}</code></p>
      </div> : null}
    </DialogContent>
  </Dialog>
}

export function ResearchWelcome({ question, disabled, onAsk, onSources, onExamples }: {
  question: string; disabled: boolean; onAsk: (prompt: string) => void; onSources: () => void; onExamples: () => void
}) {
  return <div className="ir-welcome" style={{ backgroundImage: `url(${researchArt})` }}>
    <h2>从一个可以验证的问题开始</h2>
    <p>先想清楚要观察什么，再决定怎样设计实验。</p>
    <div className="ir-starters">
      <button type="button" disabled={disabled} onClick={() => onAsk(
        `本轮先讨论方案，不修改提案。\n我的研究问题是「${question || '还在探索'}」。请用一个小例子带我想清楚要比较什么、可以观察什么，再问我一个具体的问题。`,
      )}>
        <Sparkles size={16} /> 讨论验证方法 <ArrowRight size={15} />
      </button>
      <button type="button" disabled={disabled} onClick={onSources}><Plus size={16} /> 添加资料</button>
      <button type="button" onClick={onExamples}><FlaskConical size={16} /> 查看实验样例 <ArrowUpRight size={14} /></button>
    </div>
  </div>
}

export function ResearchDialogs({ open, onClose, cid, question, experiments, startingRun, origin, onCreated, onAsk }: {
  open: 'new' | 'compare' | null; onClose: () => void; cid: string; question: string
  startingRun?: string; origin: RefObject<HTMLElement | null>
  experiments: ResearchExperimentsView | undefined; onCreated: (id: string) => void; onAsk?: (text: string) => void
}) {
  const action = useStudyAction(cid)
  const [requestId] = useState(() => createIdempotencyKey('study'))
  const initial: StudySpec = { domain: 'bandit', title: '', question: question.slice(0, 800),
    purpose: 'exploration', settings: {}, rationale: '' }
  function dismiss() { action.reset(); onClose() }
  return <Dialog open={open != null} onOpenChange={(isOpen) => { if (!isOpen && !action.isPending) dismiss() }}>
    <DialogContent className={open === 'compare' ? 'ir-dialog ir-compare-dialog' : 'ir-dialog'} returnFocusRef={origin}>
      {open === 'compare' ? <header className="ir-compare-header">
        <span className="ir-compare-emblem"><GitCompareArrows size={22} aria-hidden="true" /></span>
        <div><DialogTitle>比较实验结果</DialogTitle><DialogDescription>选择两次实测，核对条件、指标和证据。</DialogDescription></div>
      </header> : <><DialogTitle>新建实验提案</DialogTitle><DialogDescription>先保存要验证的问题和已知条件。</DialogDescription></>}
      {open === 'new' ? <ResearchStudyEditor initial={initial} examples={experiments?.examples ?? []} isNew saving={action.isPending}
        onCancel={dismiss} onSave={spec => action.mutate({ type: 'create', request_id: requestId, spec }, {
          onSuccess: experiment => { dismiss(); onCreated(experiment.id) },
        })} /> : null}
      {action.isError ? <ActionFeedback state="submit-error" description={studyError(action.error, '暂未确认保存结果。已保留你填写的内容。')} /> : null}
      {open === 'compare' ? <ResearchComparison experiments={experiments?.experiments ?? []} startingRun={startingRun}
        onAsk={onAsk ? prompt => { dismiss(); onAsk(prompt) } : undefined} /> : null}
    </DialogContent>
  </Dialog>
}
