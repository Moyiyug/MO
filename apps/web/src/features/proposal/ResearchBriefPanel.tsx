import { useEffect, useRef, useState, type RefObject } from 'react'
import { Download, Pencil } from 'lucide-react'

import { MOError } from '@/api/client'
import { useResearchBrief, useResearchBriefWrite } from '@/api/researchBrief'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import type { ResearchBriefSectionKey } from '@/types/researchBrief'

interface SectionDraft {
  key: ResearchBriefSectionKey
  text: string
  version: number
}

function downloadBrief(markdown: string) {
  const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = '研究简报.md'
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}

export function ResearchBriefPanel({ cid, open, archived, revision, onClose, trigger }: {
  cid: string
  open: boolean
  archived: boolean
  revision: string
  onClose: () => void
  trigger?: RefObject<HTMLButtonElement | null>
}) {
  const brief = useResearchBrief(cid, open && archived)
  const refresh = useResearchBriefWrite(cid)
  const save = useResearchBriefWrite(cid)
  const refreshBrief = refresh.mutate
  const seenRefresh = useRef<{ revision: string; open: boolean } | null>(null)
  const [draft, setDraft] = useState<SectionDraft | null>(null)
  const [conflict, setConflict] = useState(false)
  const [latestReadFailed, setLatestReadFailed] = useState(false)
  const [savingKey, setSavingKey] = useState<ResearchBriefSectionKey | null>(null)

  useEffect(() => {
    if (archived) {
      seenRefresh.current = null
      return
    }
    const previous = seenRefresh.current
    if (!open && !previous) return
    seenRefresh.current = { revision, open }
    if (revision !== previous?.revision || (open && !previous.open)) refreshBrief(null)
  }, [archived, open, refreshBrief, revision])

  async function saveSection(key: ResearchBriefSectionKey, text: string | null, version: number) {
    setSavingKey(key)
    setConflict(false)
    setLatestReadFailed(false)
    try {
      await save.mutateAsync({ base_version: version, sections: { [key]: text } })
      setDraft(null)
    } catch (error) {
      if (error instanceof MOError && error.status === 409) {
        setConflict(true)
        await readLatest()
      }
    } finally {
      setSavingKey(null)
    }
  }

  async function readLatest() {
    const result = await brief.refetch()
    setLatestReadFailed(result.isError)
  }

  const data = brief.data
  return <Dialog open={open} onOpenChange={(next) => { if (!next) onClose() }}>
    <DialogContent className="ir-dialog" returnFocusRef={trigger}>
      <DialogTitle>研究简报</DialogTitle>
      <DialogDescription>汇总项目已有记录。你可修订各节，并导出当前已保存的 Markdown。</DialogDescription>
      {data ? <div className="ir-actions">
        <button type="button" className="m3-btn m3-btn--filled" onClick={() => downloadBrief(data.markdown)}>
          <Download size={16} aria-hidden="true" /> 导出 Markdown
        </button>
      </div> : null}
      {!data && !refresh.isError && !brief.isError
        ? <ActionFeedback state="loading" title="正在读取研究简报" /> : null}
      {refresh.isError || (archived && brief.isError) ? <ActionFeedback
        state={data ? 'stale' : 'read-error'}
        description={data ? '本次更新失败，仍显示已读取的简报。' : '暂时无法读取研究简报。'}
        action={<button type="button" className="m3-btn m3-btn--text" onClick={() =>
          archived ? void brief.refetch() : refreshBrief(null)}>重试</button>}
      /> : null}
      {data?.warnings.length ? <div className="ir-inline-alert" role="status">
        <ul className="list-disc pl-5">{data.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>
      </div> : null}
      {data && !data.sections.length ? <p className="ir-muted">当前还没有可以整理的研究记录。</p> : null}
      {data?.sections.map((section) => {
        const editor = draft?.key === section.key ? draft : null
        return <section key={section.key} className="border-t border-[var(--m3-outline-variant)] pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold">{section.title}</h3>
            {!editor && !archived ? <div className="ir-actions">
              <button type="button" className="m3-btn m3-btn--text" aria-label={`编辑${section.title}`}
                disabled={Boolean(draft) || savingKey !== null} onClick={() => {
                  save.reset()
                  setConflict(false)
                  setDraft({ key: section.key, text: section.content, version: data.version })
                }}><Pencil size={15} aria-hidden="true" /> 编辑</button>
              {section.edited ? <button type="button" className="m3-btn m3-btn--text" disabled={Boolean(draft) || savingKey !== null}
                onClick={() => void saveSection(section.key, null, data.version)}>恢复自动内容</button> : null}
            </div> : null}
          </div>
          {section.edited ? <p className="ir-muted">已手动编辑，自动整理不会覆盖。</p> : null}
          {editor && !archived ? <div className="mt-3 space-y-2">
            <div className="m3-field"><textarea aria-label={section.title} rows={5} maxLength={12000} value={editor.text}
              disabled={savingKey !== null} onChange={(event) => setDraft({ ...editor, text: event.target.value })} /></div>
            {conflict ? <div className="space-y-2">
              <p className="ir-muted" role="status">简报已有更新，当前草稿已保留。</p>
              {latestReadFailed ? <button type="button" className="m3-btn m3-btn--text" onClick={() => void readLatest()}>重读最新版本</button>
                : <><details className="ir-detail"><summary>查看最新节内容</summary>
                  <SafeMarkdown markdown={section.content || '待补充'} />
                </details>
                  <button type="button" className="m3-btn m3-btn--outlined" disabled={savingKey !== null}
                    onClick={() => {
                      setDraft({ ...editor, version: data.version })
                      setConflict(false)
                      save.reset()
                    }}>基于最新版本继续编辑</button></>}
            </div> : null}
            <div className="ir-actions">
              <button type="button" className="m3-btn m3-btn--filled" disabled={!editor.text.trim() || savingKey !== null || conflict}
                onClick={() => void saveSection(section.key, editor.text, editor.version)}>保存</button>
              <button type="button" className="m3-btn m3-btn--text" disabled={savingKey !== null} onClick={() => {
                setDraft(null)
                setConflict(false)
                save.reset()
              }}>取消</button>
            </div>
          </div> : section.content ? <SafeMarkdown markdown={section.content} />
            : <p className="ir-muted">待补充</p>}
          {section.edited && section.generated_content !== section.content ? <details className="ir-detail mt-3">
            <summary>查看最新自动整理内容</summary>
            <SafeMarkdown markdown={section.generated_content || '待补充'} />
          </details> : null}
        </section>
      })}
      {save.isError && !(conflict && draft) ? <ActionFeedback state="submit-error"
        description={conflict ? '简报已有更新，请核对最新内容后重试。' : '简报修改未确认，请重试。'} /> : null}
    </DialogContent>
  </Dialog>
}
