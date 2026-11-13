import { AlertTriangle } from 'lucide-react'

import type { ResearchArtifact } from '@/types'

const SOURCE_LABELS = {
  deterministic_builder: '确定性构建',
  model_enhanced: '模型增强',
  targeted_regeneration: '定向再生成',
  user_revision: '用户修订',
} as const

function formatDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
}

export function ArtifactProvenance({ artifact }: { artifact: ResearchArtifact }) {
  const { provenance } = artifact
  return (
    <section className="m3-panel m3-art-prov" aria-labelledby="artifact-provenance-title">
      <p className="m3-art-code">来源 · 版本 {artifact.version}</p>
      <details><summary id="artifact-provenance-title" className="font-semibold">版本与来源</summary>
      <dl className="mt-3 space-y-2 text-sm">
        <div>
          <dt className="text-xs text-[var(--m3-on-surface-variant)]">生成方式</dt>
          <dd>{SOURCE_LABELS[provenance.authoring_source]}</dd>
        </div>
        <div>
          <dt className="text-xs text-[var(--m3-on-surface-variant)]">生成时间</dt>
          <dd>{formatDate(artifact.created_at)}</dd>
        </div>
        <div>
          <dt className="text-xs text-[var(--m3-on-surface-variant)]">计划版本</dt>
          <dd>{provenance.plan_version ?? '待补充'}</dd>
        </div>
        <div>
          <dt className="text-xs text-[var(--m3-on-surface-variant)]">输入证据</dt>
          <dd>{provenance.input_evidence_ids.length} 条</dd>
        </div>
      </dl>
      </details>

      {provenance.warnings.length > 0 && (
        <div className="mt-4 border border-m3-warn-line bg-m3-warn-surface p-3 text-sm text-m3-on-warn">
          <p className="flex items-center gap-2 font-medium">
            <AlertTriangle className="h-4 w-4" aria-hidden />来源警告
          </p>
          <ul className="mt-2 list-inside list-disc space-y-1">
            {provenance.warnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>
        </div>
      )}

      <details className="mt-4 border-t border-[var(--m3-outline-variant)] pt-3 text-xs">
        <summary className="cursor-pointer font-medium">技术标识</summary>
        <dl className="mt-2 space-y-2 break-all text-[var(--m3-on-surface-variant)]">
          <div><dt className="font-medium text-[var(--m3-on-surface)]">Artifact ID</dt><dd>{artifact.id}</dd></div>
          <div><dt className="font-medium text-[var(--m3-on-surface)]">Builder</dt><dd>{provenance.builder_name} / {provenance.builder_version}</dd></div>
          <div><dt className="font-medium text-[var(--m3-on-surface)]">Schema</dt><dd>{artifact.schema_version}</dd></div>
          <div><dt className="font-medium text-[var(--m3-on-surface)]">Fingerprint</dt><dd>{provenance.source_fingerprint}</dd></div>
          {artifact.supersedes_id && <div><dt className="font-medium text-[var(--m3-on-surface)]">Supersedes</dt><dd>{artifact.supersedes_id}</dd></div>}
          {provenance.model_profile_id && <div><dt className="font-medium text-[var(--m3-on-surface)]">Model profile</dt><dd>{provenance.model_profile_id}</dd></div>}
        </dl>
      </details>
    </section>
  )
}
