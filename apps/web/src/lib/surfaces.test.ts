/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// jsdom replaces the global URL, so resolve paths with Node's fileURLToPath.
const srcRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const read = (p: string) => readFileSync(resolve(srcRoot, p), 'utf8')
const css = read('index.css')

describe('calm surfaces', () => {
  it('report section index is not a black block', () => {
    const block = css.match(/\.mo-report-section-index\s*\{[^}]*\}/s)?.[0] ?? ''
    expect(block).not.toMatch(/background:\s*var\(--mo-ink\)/)
  })
  it('task context has no black corner bar', () => {
    expect(css).not.toMatch(/\.mo-task-context::after/)
  })
  it.each([
    'app/layouts/TaskLayout.tsx',
    'features/plan/PlanReviewView.tsx',
    'features/report/components/QualityGatePanel.tsx',
    'features/report/components/ReportArticleHeader.tsx',
    'features/report/ReportSectionReviewView.tsx',
    'features/workflow/WorkflowView.tsx',
  ])('%s has no English decorative kicker', (file) => {
    expect(read(file)).not.toMatch(/TASK \/ RESEARCH FIELD|NODE INDEX|QUALITY GATE|PLAN CONTEXT|EVIDENCE CONTEXT|READER EDITION/)
  })
  it.each([
    'features/tasks/components/TaskListItem.tsx',
    'components/common/visual/MetricChip.tsx',
    'components/common/SupportingDrawer.tsx',
    'components/common/visual/SectionRail.tsx',
  ])('%s has no sub-12px text', (file) => {
    expect(read(file)).not.toMatch(/text-\[(9|10|11)px\]|text-\[0\.6\d*rem\]/)
  })
})
