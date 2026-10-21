import { ExternalLink } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { isOpaqueId } from '@/lib/opaqueId'
import { Button } from '@/components/ui/button'
import type { ResearchArtifact } from '@/types'

import { readableLine } from '../readableLine'

interface ArtifactPayloadViewProps {
  taskId: string
  artifact: ResearchArtifact
  onOpenRepository: (repoId: string) => void
}

function evidencePath(taskId: string, evidenceId: string): string {
  const search = new URLSearchParams({ evidence: evidenceId })
  return `${routePaths.tasks.section(taskId, 'evidence')}?${search.toString()}`
}

function EvidenceLinks({ taskId, evidenceIds }: { taskId: string; evidenceIds: string[] }) {
  if (evidenceIds.length === 0) return <span className="text-xs text-m3-on-warn">暂无证据</span>
  return (
    <div className="flex flex-wrap gap-2">
      {evidenceIds.map((id, index) => (
        <Link key={id} to={evidencePath(taskId, id)} className="inline-flex items-center gap-1 border border-m3-info-line bg-m3-primary-selected px-2 py-1 font-mono text-xs text-m3-on-primary-container hover:border-m3-info-line">
          {isOpaqueId(id) ? `证据 ${index + 1}` : id}<ExternalLink className="h-3 w-3" aria-hidden />
        </Link>
      ))}
    </div>
  )
}

function EmptyValue() {
  return <span className="text-sm text-m3-on-warn">待补充</span>
}

function TextList({ items }: { items: string[] }) {
  if (items.length === 0) return <EmptyValue />
  return <ul className="list-inside list-disc space-y-1 text-sm">{items.map((item) => <li key={item}>{readableLine(item)}</li>)}</ul>
}

function ListSection({ title, items, warning = false }: { title: string; items: string[]; warning?: boolean }) {
  return (
    <section className={warning ? 'border-l-2 border-m3-warn-line pl-4' : 'border-t border-[var(--mo-line)] pt-4'}>
      <h3 className="text-sm font-semibold">{title}</h3>
      <div className="mt-2"><TextList items={items} /></div>
    </section>
  )
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return <div><dt className="text-xs text-[var(--mo-ink-muted)]">{label}</dt><dd className="mt-1 text-sm">{children}</dd></div>
}

export function ArtifactPayloadView({ taskId, artifact, onOpenRepository }: ArtifactPayloadViewProps) {
  switch (artifact.artifact_type) {
    case 'research_brief': {
      const payload = artifact.payload
      return <div className="space-y-5">
        <section><p className="font-mono text-xs uppercase text-m3-primary">研究问题</p><h2 className="mt-2 text-xl font-semibold">{payload.research_question}</h2></section>
        <ListSection title="研究目标" items={payload.objectives} />
        <ListSection title="范围" items={payload.scope} />
        <ListSection title="假设" items={payload.assumptions} />
        <ListSection title="约束" items={payload.constraints} />
        <div className="grid gap-5 md:grid-cols-2"><ListSection title="纳入标准" items={payload.inclusion_criteria} /><ListSection title="排除标准" items={payload.exclusion_criteria} /></div>
        <ListSection title="成功标准" items={payload.success_criteria} />
        <ListSection title="未知项" items={payload.unknowns} warning />
      </div>
    }
    case 'research_landscape': {
      const payload = artifact.payload
      return <div className="space-y-5">
        <section><h2 className="text-base font-semibold">方法家族</h2><div className="mt-3 grid gap-3 md:grid-cols-2">{payload.method_families.map((family) => <article key={family.id} className="border border-[var(--mo-line)] p-3"><h3 className="font-medium">{family.name}</h3><p className="mt-1 text-sm text-[var(--mo-ink-muted)]">{family.description}</p></article>)}</div></section>
        <section className="border-t border-[var(--mo-line)] pt-4"><h2 className="text-base font-semibold">研究实体</h2><div className="mt-3 space-y-3">{payload.entities.map((entity) => <article key={entity.id} className="border-l-2 border-m3-primary pl-4"><div className="flex flex-wrap items-center justify-between gap-2"><div><span className="font-mono text-xs uppercase text-m3-primary">{entity.entity_type}</span><h3 className="font-medium">{entity.name}</h3></div>{entity.entity_type === 'repository' && <Button type="button" size="sm" variant="outline" onClick={() => onOpenRepository(entity.id)}>查看仓库 {entity.name}</Button>}</div><p className="mt-2 text-sm text-[var(--mo-ink-muted)]">{entity.summary ?? '待补充'}</p><div className="mt-2"><EvidenceLinks taskId={taskId} evidenceIds={entity.evidence_ids} /></div></article>)}</div></section>
        <section className="border-t border-[var(--mo-line)] pt-4"><h2 className="text-base font-semibold">实体关系</h2><div className="mt-3 space-y-2">{payload.relationships.map((relationship, index) => <div key={`${relationship.source_id}-${relationship.target_id}-${index}`} className="grid gap-2 border border-[var(--mo-line)] p-3 sm:grid-cols-[1fr_auto_1fr]"><span>{relationship.source_id}</span><strong className="text-m3-primary">{relationship.relationship}</strong><span>{relationship.target_id}</span><div className="sm:col-span-3"><EvidenceLinks taskId={taskId} evidenceIds={relationship.evidence_ids} /></div></div>)}</div></section>
        <ListSection title="领域缺口" items={payload.field_gaps} warning />
        <section className="border-t border-[var(--mo-line)] pt-4"><h2 className="text-base font-semibold">来源覆盖</h2><dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4"><Fact label="仓库">{payload.source_coverage.repository_count}</Fact><Fact label="论文">{payload.source_coverage.paper_count}</Fact><Fact label="Web">{payload.source_coverage.web_count}</Fact><Fact label="方法">{payload.source_coverage.approach_count}</Fact></dl><div className="mt-3"><TextList items={payload.source_coverage.notes} /></div></section>
      </div>
    }
    case 'evidence_map': {
      const payload = artifact.payload
      return <div className="space-y-5">
        <section><h2 className="text-base font-semibold">论断与证据</h2><div className="mt-3 space-y-3">{payload.claim_evidence_links.map((link) => <article key={link.claim_id} className="border-l-2 border-m3-primary pl-4"><h3 className="font-medium">{link.claim_id}</h3><div className="mt-2"><EvidenceLinks taskId={taskId} evidenceIds={link.evidence_ids} /></div></article>)}</div></section>
        <section className="border-l-2 border-m3-error-line pl-4"><h2 className="text-base font-semibold">证据矛盾</h2><div className="mt-3 space-y-4">{payload.contradictions.map((item) => <article key={item.topic} className="border border-m3-error-line bg-m3-error-surface p-3"><div className="flex flex-wrap justify-between gap-2"><h3 className="font-medium">{item.topic}</h3><span className="text-xs text-m3-on-error-container">{item.resolution_status}</span></div><div className="mt-3 grid gap-3 md:grid-cols-2"><div><p className="text-sm">{item.left.summary}</p><div className="mt-2"><EvidenceLinks taskId={taskId} evidenceIds={item.left.evidence_ids} /></div></div><div><p className="text-sm">{item.right.summary}</p><div className="mt-2"><EvidenceLinks taskId={taskId} evidenceIds={item.right.evidence_ids} /></div></div></div></article>)}</div></section>
        <section className="border-l-2 border-m3-warn-line pl-4"><h2 className="text-base font-semibold">覆盖缺口</h2><div className="mt-3 space-y-3">{payload.coverage_gaps.map((gap) => <article key={gap.topic} className="border border-m3-warn-line bg-m3-warn-surface p-3"><h3 className="font-medium">{gap.topic}</h3><p className="mt-1 text-sm">{gap.reason}</p><div className="mt-2"><TextList items={gap.required_evidence} /></div></article>)}</div></section>
        <section className="border-t border-[var(--mo-line)] pt-4"><h2 className="text-base font-semibold">来源强度</h2><dl className="mt-3 grid grid-cols-3 gap-3"><Fact label="强">{payload.source_strength_summary.strong}</Fact><Fact label="中">{payload.source_strength_summary.medium}</Fact><Fact label="弱">{payload.source_strength_summary.weak}</Fact></dl><div className="mt-3"><TextList items={payload.source_strength_summary.notes} /></div></section>
        <ListSection title="未解问题" items={payload.unresolved_questions} warning />
      </div>
    }
    case 'method_assessment': {
      const payload = artifact.payload
      return <div className="space-y-5">{payload.methods.map((method) => <article key={method.method_id} className="border-t-2 border-m3-primary pt-4"><h2 className="text-lg font-semibold">{method.name}</h2><dl className="mt-3 grid gap-4 md:grid-cols-2"><Fact label="概念贡献">{method.conceptual_contribution}</Fact><Fact label="经验支持">{method.empirical_support}</Fact><Fact label="实现成熟度">{method.implementation_maturity}</Fact><Fact label="可复现性">{method.reproducibility}</Fact><Fact label="可迁移性">{method.transferability}</Fact></dl><div className="mt-4"><ListSection title="局限" items={method.limitations} warning /></div><section className="mt-4"><h3 className="text-sm font-semibold">对比证据</h3><div className="mt-2 space-y-3">{method.comparison_evidence.map((item) => <div key={item.criterion} className="border border-[var(--mo-line)] p-3"><h4 className="font-medium">{item.criterion}</h4><p className="mt-1 text-sm">{item.assessment}</p><div className="mt-2"><EvidenceLinks taskId={taskId} evidenceIds={item.evidence_ids} /></div></div>)}</div></section></article>)}</div>
    }
    case 'experiment_plan': {
      const payload = artifact.payload
      return <div className="space-y-5">
        <section><h2 className="text-base font-semibold">可证伪假设</h2><div className="mt-3 space-y-3">{payload.hypotheses.map((hypothesis) => <article key={hypothesis.id} className="border-l-2 border-m3-primary pl-4"><h3 className="font-medium">{hypothesis.statement}</h3><p className="mt-1 text-sm text-[var(--mo-ink-muted)]">{hypothesis.rationale}</p><div className="mt-2"><EvidenceLinks taskId={taskId} evidenceIds={hypothesis.evidence_ids} /></div><div className="mt-3"><ListSection title="假设证伪标准" items={hypothesis.falsification_criteria} warning /></div></article>)}</div></section>
        <div className="grid gap-5 md:grid-cols-2"><ListSection title="基线" items={payload.baselines} /><ListSection title="数据集" items={payload.datasets} /><ListSection title="指标" items={payload.metrics} /><ListSection title="消融实验" items={payload.ablations} /></div>
        <section className="border-t border-[var(--mo-line)] pt-4"><h2 className="text-base font-semibold">变量</h2><div className="mt-3 grid gap-4 md:grid-cols-3"><ListSection title="自变量" items={payload.variables.independent} /><ListSection title="因变量" items={payload.variables.dependent} /><ListSection title="控制变量" items={payload.variables.controlled} /></div></section>
        <ListSection title="资源需求" items={payload.resource_requirements} />
        <ListSection title="总体证伪标准" items={payload.falsification_criteria} warning />
        <ListSection title="预期产出" items={payload.expected_outputs} />
        <ListSection title="执行风险" items={payload.execution_risks} warning />
      </div>
    }
    case 'decision_memo': {
      const payload = artifact.payload
      return <div className="space-y-5">
        <section><p className="font-mono text-xs uppercase text-m3-primary">决策范围</p><h2 className="mt-2 text-xl font-semibold">{payload.decision_scope}</h2><p className="mt-2 text-sm text-[var(--mo-ink-muted)]">信心说明：{payload.confidence_statement}</p></section>
        <section className="border-t border-[var(--mo-line)] pt-4"><h2 className="text-base font-semibold">场景化建议</h2><div className="mt-3 space-y-3">{payload.recommendations.map((item) => <article key={item.scenario} className="border-l-2 border-m3-primary pl-4"><p className="font-mono text-xs uppercase text-m3-primary">{item.scenario}</p><h3 className="mt-1 font-medium">{item.recommendation}</h3><p className="mt-1 text-sm">{item.rationale}</p>{item.requires_user_review && <p className="mt-2 text-xs text-m3-on-warn">需要用户复核</p>}<div className="mt-2"><EvidenceLinks taskId={taskId} evidenceIds={item.evidence_ids} /></div></article>)}</div></section>
        <section className="border-t border-[var(--mo-line)] pt-4"><h2 className="text-base font-semibold">备选项</h2><div className="mt-3 space-y-3">{payload.alternatives.map((item) => <article key={item.name} className="border border-[var(--mo-line)] p-3"><h3 className="font-medium">{item.name}</h3><div className="mt-2"><TextList items={item.tradeoffs} /></div><div className="mt-2"><EvidenceLinks taskId={taskId} evidenceIds={item.evidence_ids} /></div></article>)}</div></section>
        <section className="border-t border-[var(--mo-line)] pt-4"><h2 className="text-base font-semibold">决策触发条件</h2><dl className="mt-3 space-y-3">{payload.decision_triggers.map((item) => <div key={item.condition} className="grid gap-2 border border-[var(--mo-line)] p-3 md:grid-cols-2"><Fact label="条件">{item.condition}</Fact><Fact label="动作">{item.action}</Fact></div>)}</dl></section>
        <ListSection title="局限" items={payload.limitations} warning />
        <ListSection title="必需后续检查" items={payload.required_next_checks} warning />
      </div>
    }
  }
}
