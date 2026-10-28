import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { createJiti } from 'jiti'

const jiti = createJiti(import.meta.url)

test('repo URL validation mirrors the M3 frontend boundary', async () => {
  const { isValidRepoUrl, validateRepoUrlList } = await jiti.import(
    '../src/lib/repoValidation.ts',
  )

  assert.equal(isValidRepoUrl('https://github.com/owner/repo'), true)
  assert.equal(isValidRepoUrl('http://github.com/owner/repo'), false)
  assert.equal(isValidRepoUrl('https://example.com/owner/repo'), false)
  assert.equal(validateRepoUrlList([]), null)
  assert.equal(
    validateRepoUrlList([
      'https://github.com/o/r1',
      'https://github.com/o/r2',
      'https://github.com/o/r3',
      'https://github.com/o/r4',
      'https://github.com/o/r5',
      'https://github.com/o/r6',
    ]),
    '最多 5 个仓库 URL',
  )
})

test('rubric validation accepts relative weights and rejects negative or empty totals', async () => {
  const { isRubricValid } = await jiti.import('../src/types/plan.ts')

  assert.equal(
    isRubricValid({
      reproducibility: 0.3,
      documentation: 0.2,
      research_value: 0.2,
      engineering_fit: 0.2,
      extensibility: 0.1,
    }),
    true,
  )
  // Relative importance: any positive total is valid; the server normalizes it.
  assert.equal(isRubricValid({ reproducibility: 0.3 }), true)
  assert.equal(isRubricValid({ reproducibility: 2, documentation: 1 }), true)
  assert.equal(isRubricValid({ reproducibility: 0.5, documentation: -0.1 }), false)
  assert.equal(isRubricValid({ reproducibility: 0, documentation: 0 }), false)
  assert.equal(isRubricValid({}), false)
})

test('workflow graph respects backend skipped step status', async () => {
  const { buildStepGraph, stepStatusToDisplayStatus } = await jiti.import(
    '../src/features/workflow/buildGraph.ts',
  )
  const skippedStep = {
    id: 'step_report',
    node_id: 'report_writer',
    title: '报告生成',
    description: '生成报告',
    tool: 'report_writer',
    risk_level: 'medium',
    requires_approval: true,
    expected_outputs: ['markdown_report'],
    depends_on: [],
    user_editable: true,
    status: 'skipped',
  }
  const pendingStep = { ...skippedStep, id: 'step_repo', node_id: 'repo_ingest', status: 'pending' }

  assert.equal(stepStatusToDisplayStatus(skippedStep), 'skipped')
  assert.equal(stepStatusToDisplayStatus(pendingStep), 'pending')

  const graph = buildStepGraph([skippedStep])
  assert.equal(graph.nodes[0].data.displayStatus, 'skipped')
})

test('report views do not use pathname page-mode', async () => {
  const { legacyRoutePaths } = await jiti.import('../src/app/routePaths.ts')
  const overviewSource = await readFile(
    new URL('../src/features/report/ReportOverviewView.tsx', import.meta.url),
    'utf8',
  )
  const sectionSource = await readFile(
    new URL('../src/features/report/ReportSectionReviewView.tsx', import.meta.url),
    'utf8',
  )

  assert.equal(legacyRoutePaths.reportFull, 'report/full')
  assert.doesNotMatch(`${overviewSource}\n${sectionSource}`, /getReportViewMode|pathname\.includes/)
})

test('SafeMarkdown uses sanitize and no raw HTML escape hatch', async () => {
  const safeMarkdownSource = await readFile(
    new URL('../src/components/common/SafeMarkdown.tsx', import.meta.url),
    'utf8',
  )

  assert.match(safeMarkdownSource, /rehype-sanitize/)
  // Every plugin chain starts with the sanitizer (readable/cite plugins only run on sanitized trees).
  const chains = [...safeMarkdownSource.matchAll(/rehypePlugins=\{([^\n]+)\}/g)].map((m) => m[1])
  assert.ok(chains.length > 0)
  for (const chain of chains) {
    for (const arr of chain.match(/\[rehype[A-Za-z]+[^\]]*\]/g) ?? []) {
      if (!arr.startsWith('[rehypeReadable')) assert.match(arr, /^\[rehypeSanitize\b/)
    }
  }
  assert.doesNotMatch(safeMarkdownSource, /rehype-raw|rehypeRaw/)
  assert.equal(safeMarkdownSource.includes('dangerouslySetInnerHTML'), false)
})
