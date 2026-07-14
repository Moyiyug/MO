import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createJiti } from 'jiti'

const jiti = createJiti(import.meta.url)

test('report paths centralize canonical data and evidence destinations', async () => {
  const { legacyRoutePaths, routePaths } = await jiti.import('../src/app/routePaths.ts')

  assert.equal(routePaths.tasks.section('task-1', 'artifacts'), '/tasks/task-1/artifacts')
  assert.equal(routePaths.tasks.section('task-1', 'evidence'), '/tasks/task-1/evidence')
  assert.equal(legacyRoutePaths.reportData, 'report/data')
  assert.equal(legacyRoutePaths.reportEvidence, 'report/evidence')
})

test('report types keep explicit section metadata contract', async () => {
  const reportTypes = await readFile(
    new URL('../src/types/report.ts', import.meta.url),
    'utf8',
  )

  assert.match(reportTypes, /ReportSectionMetadata/)
  assert.match(reportTypes, /structured_markdown/)
  assert.match(reportTypes, /seed_narratives/)
  assert.match(reportTypes, /seed_structured_data/)
  assert.match(reportTypes, /polish_status/)
})

test('Report V3 views render sanitized versioned snapshots and evidence', async () => {
  const overview = await readFile(
    new URL('../src/features/report/ReportOverviewView.tsx', import.meta.url),
    'utf8',
  )
  const section = await readFile(
    new URL('../src/features/report/ReportSectionReviewView.tsx', import.meta.url),
    'utf8',
  )

  assert.match(overview, /useReportVersion/)
  assert.match(overview, /useReportQuality/)
  assert.match(overview, /SafeMarkdown/)
  assert.match(section, /SafeMarkdown/)
  assert.match(section, /ClaimLabel/)
  assert.match(section, /evidencePath/)
  assert.match(section, /SectionRegenerateDialog/)
})

test('router has no pathname-driven report view mode', async () => {
  const router = await readFile(
    new URL('../src/app/router.tsx', import.meta.url),
    'utf8',
  )

  assert.doesNotMatch(router, /getReportViewMode|pathname\.includes/)
  assert.match(router, /createLegacyRedirect/)
})

test('legacy task pages and pathname report components are removed', () => {
  const webRoot = fileURLToPath(new URL('..', import.meta.url))
  const obsolete = [
    'src/pages/HistoryPage.tsx',
    'src/pages/TaskCreatePage.tsx',
    'src/pages/PlanReviewPage.tsx',
    'src/pages/WorkflowPage.tsx',
    'src/pages/ComparisonPage.tsx',
    'src/pages/ReportPage.tsx',
    'src/features/report/components/reportCanonicalRouting.test.tsx',
    'src/features/report/components/ReportWarningsCard.tsx',
    'src/features/report/components/reportViewUtils.ts',
    'src/features/report/components/ReportStructuredMarkdown.tsx',
    'src/features/report/components/ReportSeedDataPanel.tsx',
    'src/features/report/components/ReportSectionDataView.tsx',
    'src/features/report/components/ReportReaderSection.tsx',
    'src/features/report/components/ReportReaderOverview.tsx',
    'src/features/report/components/ReportReaderFull.tsx',
    'src/features/report/components/ReportNavigationPanel.tsx',
    'src/features/report/components/ReportEvidenceView.tsx',
    'src/features/report/components/ReportEvidenceRefs.tsx',
    'src/features/report/components/ReportDataOverview.tsx',
    'src/features/report/components/ReportClaimList.tsx',
  ]

  for (const file of obsolete) {
    assert.equal(existsSync(resolve(webRoot, file)), false, file)
  }
})
