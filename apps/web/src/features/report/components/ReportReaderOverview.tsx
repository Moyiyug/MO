import { Link } from 'react-router-dom'
import { BookOpen, Database, FileText, ShieldAlert, TrendingUp } from 'lucide-react'

import { routePaths } from '@/app/routePaths'
import { ClaimLabel } from '@/components/common/ClaimLabel'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { MetricChip } from '@/components/common/visual'
import { Card, CardContent } from '@/components/ui/card'
import { REPORT_VIEW_COPY } from '@/lib/uiCopy'
import type { ReportResponse } from '@/types/report'

import { ReportWarningsCard } from './ReportWarningsCard'

function depthLabel(depth: string): string {
  if (depth === 'deep') return '深入'
  if (depth === 'medium') return '中等'
  return '浅层'
}

function confidenceLabel(level: string): string {
  if (level === 'high') return '高'
  if (level === 'medium') return '中'
  return '低'
}

interface ReportReaderOverviewProps {
  taskId: string
  taskGoal?: string
  report: ReportResponse
  repoCount: number
  pendingCount: number
  weakClaimCount: number
}

export function ReportReaderOverview({
  taskId,
  taskGoal,
  report,
  repoCount,
  pendingCount,
  weakClaimCount,
}: ReportReaderOverviewProps) {
  const reportPath = routePaths.tasks.section(taskId, 'report')
  const artifactsPath = routePaths.tasks.section(taskId, 'artifacts')
  const evidencePath = routePaths.tasks.section(taskId, 'evidence')
  const synthesis = report.research_synthesis
  const quality = report.research_quality
  const findings = report.key_findings ?? []
  const recommendations = report.recommendation_summary ?? []

  return (
    <div className="space-y-4">
      {/* 结论先行 */}
      {synthesis && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <div className="flex items-center gap-2">
              <TrendingUp className="h-5 w-5 text-blue-600" aria-hidden />
              <h2 className="text-lg font-semibold">结论先行</h2>
            </div>
            <SafeMarkdown
              markdown={
                synthesis.thesis ||
                report.executive_summary ||
                `本次调研围绕「${taskGoal ?? '未命名任务'}」展开。`
              }
            />
            {synthesis.key_insights.length > 0 && (
              <div className="space-y-2">
                <p className="text-sm font-medium text-muted-foreground">关键洞察</p>
                <ul className="list-disc space-y-1 pl-5 text-sm">
                  {synthesis.key_insights.slice(0, 3).map((insight, i) => (
                    <li key={i}>{insight}</li>
                  ))}
                </ul>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* 可信度与边界 */}
      {quality && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h2 className="text-lg font-semibold">可信度与边界</h2>
            <div className="flex flex-wrap gap-2">
              <MetricChip
                label="研究深度"
                value={depthLabel(quality.research_depth)}
                tone={quality.research_depth === 'deep' ? 'green' : quality.research_depth === 'medium' ? 'blue' : 'amber'}
              />
              <MetricChip
                label="置信度"
                value={confidenceLabel(quality.confidence_level)}
                tone={quality.confidence_level === 'high' ? 'green' : quality.confidence_level === 'medium' ? 'blue' : 'amber'}
              />
              <MetricChip label="仓库" value={repoCount} />
              {pendingCount > 0 && (
                <MetricChip label="待确认" value={pendingCount} tone="amber" />
              )}
            </div>
            {quality.limitations.length > 0 && (
              <div className="space-y-1">
                <p className="text-sm font-medium text-muted-foreground">限制</p>
                {quality.limitations.slice(0, 4).map((item, i) => (
                  <p key={i} className="text-sm text-muted-foreground">
                    - {item}
                  </p>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* fallback: 无 synthesis 时显示旧版摘要 */}
      {!synthesis && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <div className="flex items-center gap-2">
              <FileText className="h-5 w-5 text-muted-foreground" aria-hidden />
              <h2 className="text-lg font-semibold">报告摘要</h2>
            </div>
            <SafeMarkdown
              markdown={
                report.executive_summary ||
                `本次调研围绕「${taskGoal ?? '未命名任务'}」展开。`
              }
            />
            <div className="flex flex-wrap gap-2">
              <MetricChip label="仓库" value={repoCount} />
              <MetricChip label="章节" value={report.sections.length} tone="slate" />
              {pendingCount > 0 && (
                <MetricChip label="待确认" value={pendingCount} tone="amber" />
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {findings.length > 0 && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h2 className="text-lg font-semibold">关键发现</h2>
            <div className="grid gap-3 md:grid-cols-2">
              {findings.slice(0, 6).map((finding, index) => (
                <div
                  key={`${finding.title}-${index}`}
                  className="rounded-lg border bg-background/70 p-3"
                >
                  <div className="mb-2 flex flex-wrap items-center gap-2">
                    <ClaimLabel label={finding.label} />
                    {finding.requires_user_review && (
                      <span className="text-xs text-amber-700">需审阅</span>
                    )}
                  </div>
                  <p className="text-sm font-medium">{finding.title}</p>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {finding.summary}
                  </p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {recommendations.length > 0 && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h2 className="text-lg font-semibold">场景化建议</h2>
            <div className="space-y-3">
              {recommendations.map((rec) => (
                <div key={rec.scenario} className="rounded-lg border p-3">
                  <div className="mb-2 flex flex-wrap items-center gap-2">
                    <p className="font-medium">{rec.scenario}</p>
                    {rec.requires_user_review && (
                      <span className="text-xs text-amber-700">需审阅</span>
                    )}
                  </div>
                  <p className="text-sm">{rec.recommendation}</p>
                  <p className="mt-1 text-xs text-muted-foreground">{rec.rationale}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      <ReportWarningsCard
        warnings={report.pending_warnings}
        weakClaimCount={weakClaimCount}
      />

      {/* 阅读入口 */}
      <Card>
        <CardContent className="space-y-3 pt-6">
          <h2 className="text-lg font-semibold">阅读入口</h2>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <Link
              to={reportPath}
              className="rounded-lg border bg-muted/25 p-4 transition-colors hover:border-blue-300 hover:bg-blue-50"
            >
              <BookOpen className="mb-2 h-4 w-4 text-blue-700" aria-hidden />
              <p className="font-medium">{REPORT_VIEW_COPY.readerFull.label}</p>
              <p className="mt-1 text-sm text-muted-foreground">
                {REPORT_VIEW_COPY.readerFull.description}
              </p>
            </Link>
            <div className="rounded-lg border p-4">
              <FileText className="mb-2 h-4 w-4 text-slate-700" aria-hidden />
              <p className="font-medium">按章节阅读</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {report.sections.slice(0, 6).map((section) => (
                  <Link
                    key={section.key}
                    to={routePaths.tasks.reportSection(taskId, section.key)}
                    className="rounded-md border px-2 py-1 text-xs text-muted-foreground transition-colors hover:border-blue-300 hover:text-blue-700"
                  >
                    {section.title}
                  </Link>
                ))}
              </div>
            </div>
            <Link
              to={artifactsPath}
              className="rounded-lg border bg-muted/25 p-4 transition-colors hover:border-blue-300 hover:bg-blue-50"
            >
              <Database className="mb-2 h-4 w-4 text-blue-700" aria-hidden />
              <p className="font-medium">{REPORT_VIEW_COPY.dataOverview.label}</p>
              <p className="mt-1 text-sm text-muted-foreground">
                {REPORT_VIEW_COPY.dataOverview.description}
              </p>
            </Link>
            <Link
              to={evidencePath}
              className="rounded-lg border bg-muted/25 p-4 transition-colors hover:border-blue-300 hover:bg-blue-50"
            >
              <ShieldAlert className="mb-2 h-4 w-4 text-amber-700" aria-hidden />
              <p className="font-medium">{REPORT_VIEW_COPY.evidence.label}</p>
              <p className="mt-1 text-sm text-muted-foreground">
                弱证据、缺失证据和来源定位在这里集中查看。
              </p>
            </Link>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
