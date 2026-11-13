import { PaperExcerpt } from '@/components/common/PaperExcerpt'
import { cardText } from '@/lib/cardText'
import { AlertTriangle, ExternalLink } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { ClaimLabel } from '@/components/common/ClaimLabel'
import { ARTIFACT_PRESENTATIONS } from '@/features/research-artifacts/artifactPresentation'
import { OpaqueId } from '@/components/common/OpaqueId'
import { toPlainText } from '@/lib/plainExcerpt'
import type { EvidenceItem } from '@/types'

import type { EvidenceRelationship } from '../evidenceRelationships'

interface EvidenceRelationshipPanelProps {
  taskId: string
  evidence?: EvidenceItem
  relationship?: EvidenceRelationship
  missingTargetId?: string
  relationshipLoadFailed: boolean
  reportVersion?: number
  reportSection?: string
}

const USED_BY_LABELS: Record<string, string> = {
  paper_scout: '论文调研',
  mechanism_explainer: '机理讲解',
}

function artifactPath(taskId: string, artifactType: EvidenceRelationship['artifacts'][number]['artifactType'], version: number, reportVersion?: number, section?: string) {
  const search = new URLSearchParams({ artifact: artifactType, version: String(version) })
  if (reportVersion) search.set('reportVersion', String(reportVersion))
  if (section) search.set('section', section)
  return `${routePaths.tasks.section(taskId, 'artifacts')}?${search.toString()}`
}

function TechnicalDetails({ evidenceId, className }: { evidenceId: string, className: string }) {
  const [isOpen, setIsOpen] = useState(false)

  return (
    <details className={className} onToggle={(event) => setIsOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer">技术详情</summary>
      {isOpen && <p className="mt-2 break-all font-mono">{evidenceId}</p>}
    </details>
  )
}

export function EvidenceRelationshipPanel({
  taskId,
  evidence,
  relationship,
  missingTargetId,
  relationshipLoadFailed,
  reportVersion,
  reportSection,
}: EvidenceRelationshipPanelProps) {
  return (
    <aside className="m3-panel m3-sticky-side m3-evi-side min-w-0" role="region" aria-label="证据关系">
      <p className="m3-evi-kicker">关联 · 论断 · 产物</p>
      <h2 className="m3-evi-side-title">证据关系</h2>
      {reportVersion && reportSection && (
        <Link to={routePaths.tasks.reportSectionEvidence(taskId, reportSection, reportVersion, evidence?.id ?? missingTargetId ?? '')} className="inline-flex text-sm text-m3-primary">在报告中查看</Link>
      )}

      {missingTargetId && !evidence && (
        <div className="mt-4 border border-m3-warn-line bg-m3-warn-surface p-3 text-sm text-m3-on-warn">
          <p className="font-medium">链接的证据不存在</p>
          <p className="mt-1">可清除链接目标或等待工作流恢复该对象。</p>
          <TechnicalDetails
            key={missingTargetId}
            evidenceId={missingTargetId}
            className="mt-2 text-xs text-m3-on-warn"
          />
        </div>
      )}

      {evidence && (
        <>
          <div className="mt-4 border-t border-[var(--m3-outline-variant)] pt-3">
            {evidence.source_type === 'paper' && evidence.quote_or_summary.includes('\n>') ? (
              <PaperExcerpt item={evidence} className="mt-2" />
            ) : (
              <p className="mt-2 text-sm">{toPlainText(evidence.quote_or_summary)}</p>
            )}
            <p className="mt-3 text-m3-on-surface-variant">原文位置：{evidence.locator || '来源未提供定位信息'}</p>
            <TechnicalDetails
              key={evidence.id}
              evidenceId={evidence.id}
              className="mt-3 text-xs text-m3-on-surface-variant"
            />
            {evidence.used_by.length > 0 && (
              <div className="mt-3">
                <h3 className="text-xs font-medium text-m3-on-surface-variant">执行使用位置</h3>
                <ul className="mt-1 list-inside list-disc text-sm">{evidence.used_by.map((value) => <li key={value}><OpaqueId value={USED_BY_LABELS[value] ?? value} label="仓库 ID" /></li>)}</ul>
              </div>
            )}
          </div>

          <section className="mt-5 border-t border-[var(--m3-outline-variant)] pt-4">
            <h3 className="text-sm font-semibold">关联论断</h3>
            {!relationship || relationship.claims.length === 0 ? <p className="mt-2 text-sm text-m3-on-surface-variant">暂无可解析的论断关系。</p> : (
              <div className="mt-3 space-y-3">
                {relationship.claims.map((claim) => (
                  <article key={`${claim.artifactId}-${claim.claimId}`} className="m3-sheet-card">
                    <ClaimLabel label={claim.label} />
                    <p className="mt-2 text-sm">{cardText(claim.claim)}</p>
                    <Link to={artifactPath(taskId, claim.artifactType, claim.artifactVersion, reportVersion, reportSection)} className="mt-2 inline-flex items-center gap-1 text-xs text-m3-on-primary-container hover:underline">
                      {ARTIFACT_PRESENTATIONS[claim.artifactType].label} · 版本 {claim.artifactVersion}<ExternalLink className="h-3 w-3" aria-hidden />
                    </Link>
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="mt-5 border-t border-[var(--m3-outline-variant)] pt-4">
            <h3 className="text-sm font-semibold">关联产物</h3>
            {!relationship || relationship.artifacts.length === 0 ? <p className="mt-2 text-sm text-m3-on-surface-variant">暂无可解析的产物关系。</p> : (
              <ul className="mt-2 space-y-2">
                {relationship.artifacts.map((artifact) => (
                  <li key={artifact.artifactId}>
                    <Link to={artifactPath(taskId, artifact.artifactType, artifact.version, reportVersion, reportSection)} className="inline-flex items-center gap-1 text-sm text-m3-on-primary-container hover:underline">
                      {ARTIFACT_PRESENTATIONS[artifact.artifactType].label} · 版本 {artifact.version}<ExternalLink className="h-3 w-3" aria-hidden />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {relationship && relationship.missingClaimIds.length > 0 && (
            <div className="mt-5 border border-m3-warn-line bg-m3-warn-surface p-3 text-sm text-m3-on-warn">
              <p className="flex items-center gap-2 font-medium"><AlertTriangle className="h-4 w-4" aria-hidden />关联对象缺失</p>
              <p className="mt-1">证据图谱仍引用下列 claim，但当前产物中未找到对象：</p>
              <ul className="mt-2 list-inside list-disc">{relationship.missingClaimIds.map((id) => <li key={id} className="break-all">{id}</li>)}</ul>
            </div>
          )}
        </>
      )}

      {relationshipLoadFailed && (
        <div className="mt-5 border border-m3-warn-line bg-m3-warn-surface p-3 text-sm text-m3-on-warn">
          部分产物关系加载失败；证据本体仍可阅读，可稍后重试。
        </div>
      )}
    </aside>
  )
}
