// Offline browser fixture only; never part of the application router.
import { createRoot } from 'react-dom/client'
import { SafeMarkdown } from '../../../src/components/common/SafeMarkdown'
import { AssistantStream } from '../../../src/features/agent/components/AssistantStream'
import { NotebookMarkdown } from '../../../src/features/notebook/NotebookMarkdown'
import type { ChunkIndex } from '../../../src/features/notebook/useChunkIndex'

export function showReadingGallery({ answer, code, width }: { answer: string; code: string[]; width: number }) {
  const host = document.createElement('div')
  host.id = 'offline-reading-gallery'
  host.className = 'm3-scope'
  Object.assign(host.style, { position: 'fixed', inset: '0', zIndex: '9999', overflow: 'auto', padding: '16px', background: 'var(--m3-surface)' })
  document.body.append(host)
  const chunks: ChunkIndex = { byRef: {}, titleByPrefix: {}, sourceIdByPrefix: {}, deletedByPrefix: { S5: '已删除的离线来源' } }
  for (let i = 1; i <= 4; i++) {
    const ref = `S${i}.1`, title = `离线来源 ${i}`
    chunks.titleByPrefix[`S${i}`] = title
    chunks.sourceIdByPrefix[`S${i}`] = `source-${i}`
    chunks.byRef[ref] = { ref, sourceId: `source-${i}`, sourceTitle: title, sourceKind: 'text', text: `支持引用 ${i} 的离线片段`, meta: {} }
  }
  const source = (ref: string) => { host.dataset.lastSource = ref }
  const literalCode = 'print("[S1.1] [E01] （待核实） 「推断」")\n  keep_spaces  '
  const root = createRoot(host)
  root.render(<div style={{ width, maxWidth: '100%' }}>
    <section data-gallery-frame="stream"><AssistantStream content={answer} renderMarkdown={content => <NotebookMarkdown content={content} chunks={chunks} onSourceRef={source} pending className="mo-msg-prose" />} /></section>
    <section data-gallery-frame="final"><div className="mo-agent-message-assistant"><NotebookMarkdown content={answer} chunks={chunks} onSourceRef={source} className="mo-msg-prose" /></div></section>
    <section data-gallery-code>{code.map((line, i) => <div data-code-length={line.length} key={i}><SafeMarkdown markdown={`\`\`\`text\n${line}\n\`\`\``} /></div>)}</section>
    <section data-gallery-literal><NotebookMarkdown content={`\`\`\`python\n${literalCode}\n\`\`\``} chunks={chunks} evidenceIds={['offline-evidence']} onSourceRef={source} /></section>
    <section data-gallery-table><SafeMarkdown markdown={`| ${Array.from({ length: 12 }, (_, i) => `列${i + 1}`).join(' | ')} |\n| ${Array(12).fill('---').join(' | ')} |\n| ${Array(12).fill('不可拆分标识abcdefghijk').join(' | ')} |`} /></section>
  </div>)
  return () => { root.unmount(); host.remove() }
}
