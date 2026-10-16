import { describe, expect, it } from 'vitest'

import type { CodeLocation, MechanismExplainer, MechanismFigure, MechanismPath, ReportSnapshot } from '@/types'

import { figureFor, locationLabel, phasesOf, stepAnchor } from './mechanismModel'

function location(path: string): CodeLocation {
  return { path, start_line: 1, end_line: 2, symbol: null, language: 'python' }
}

function path(phase: MechanismPath['phase'], title: string): MechanismPath {
  return {
    path_id: `${phase}-${title}`,
    phase,
    title,
    entry: location('entry.py'),
    steps: [],
    edges: [],
    analogy: null,
    uncovered: [],
  }
}

function explainer(): MechanismExplainer {
  const repo = (name: string, paths: MechanismPath[]) => ({
    source_uri: name,
    repo_name: name,
    snapshot_ref: null,
    languages: ['python'],
    binding_kind: 'pure_python' as const,
    one_line: null,
    signature_map: '',
    paths,
    params: [],
    highlights: [],
    misconceptions: [],
    coverage: { files_read: 0, functions_traced: 0, llm_calls: 0, cost_tokens: { prompt: 0, completion: 0 }, capped: false },
    status: 'ok' as const,
    skip_reason: null,
  })
  return {
    schema_version: 'mechanism-v1',
    repos: [
      repo('hnswlib', [path('query', '查询'), path('build', '建索引')]),
      repo('Annoy', [path('build', '建树'), path('train', '训练')]),
    ],
    alignments: [],
    generated_at: null,
  }
}

describe('mechanismModel', () => {
  it('lists phases in first-seen path order', () => {
    expect(phasesOf(explainer())).toEqual(['query', 'build', 'train'])
  })

  it('formats a code location as path and line range', () => {
    expect(locationLabel({
      path: 'hnswlib/hnswalg.h',
      start_line: 245,
      end_line: 301,
      symbol: 'searchKnn',
      language: 'cpp',
    })).toBe('hnswlib/hnswalg.h:L245-L301')
  })

  it('shows a single line without a fake range', () => {
    expect(locationLabel({ path: 'a.h', start_line: 956, end_line: 956, symbol: 'f', language: 'cpp' })).toBe('a.h:L956')
  })

  it('picks the figure for a phase and ignores a missing list', () => {
    const figure: MechanismFigure = {
      phase: 'query',
      svg: '<svg></svg>',
      layout: {
        figure_id: 'fig-4-1',
        number: '图 4-1',
        caption: 'hnswlib 与 Annoy：查询流程',
        columns: ['hnswlib', 'Annoy'],
        width: 10,
        height: 10,
        rows: [],
        edges: [],
        desc: '',
      },
    }
    const snapshot = { mechanism_figures: [figure] } as ReportSnapshot
    expect(figureFor(snapshot, 'query')).toBe(figure)
    expect(figureFor(snapshot, 'build')).toBeUndefined()
    expect(figureFor({} as ReportSnapshot, 'query')).toBeUndefined()
  })

  it('makes a step id safe for an html anchor', () => {
    expect(stepAnchor('query:search base')).toBe('mech-step-query-search-base')
  })
})

import { stepNumbers as numbersPerColumn } from './mechanismModel'
describe('stepNumbers', () => {
  it('numbers each repo column consecutively across empty rows', () => {
    const layout = { rows: [
      { cells: [{ step_id: 'a1' }, { step_id: 'b1' }] },
      { cells: [{ step_id: 'a2' }, null] },
      { cells: [{ step_id: 'a3' }, { step_id: 'b2' }] },
      { cells: [null, { step_id: 'b3' }] },
    ] }
    const n = numbersPerColumn(layout)
    expect([n.get('a1'), n.get('a2'), n.get('a3')]).toEqual([1, 2, 3])
    expect([n.get('b1'), n.get('b2'), n.get('b3')]).toEqual([1, 2, 3])
  })
})

import { bindingLabel } from './MechanismChapter'
describe('bindingLabel', () => {
  it('hides unknown and translates known kinds', () => {
    expect(bindingLabel('unknown')).toBeNull()
    expect(bindingLabel('pure_python')).toBe('纯 Python')
  })
})
