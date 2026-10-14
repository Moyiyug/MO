import type { MechanismFigure } from '@/types'

/** Layout JSON for the same input as `tests/fixtures/mechanism/figures/hnsw_like.svg`. */
export const hnswLikeFigure: MechanismFigure = {
  phase: 'query',
  svg: 'BACKEND_SVG_MUST_NOT_BE_INJECTED',
  layout: {
    figure_id: 'fig-4-1',
    number: '图 4-1',
    caption: 'hnswlib 与 Annoy：查询流程',
    columns: ['hnswlib', 'Annoy'],
    width: 692,
    height: 262,
    desc: '左栏 hnswlib 共 3 步：1 选择入口层；2 沿图向下走；3 收集近邻。右栏 Annoy 共 2 步：1 进入随机树；2 返回近邻。第 2 行两者不同：Annoy 无对应步骤。',
    rows: [
      {
        index: 0,
        y: 56,
        h: 38,
        diff: false,
        cells: [
          { step_id: 'h1', repo_index: 0, order: 1, lines: ['选择入口层'], status: 'confirmed', x: 52, y: 56, w: 260, h: 38 },
          { step_id: 'a1', repo_index: 1, order: 1, lines: ['进入随机树'], status: 'confirmed', x: 384, y: 56, w: 260, h: 38 },
        ],
      },
      {
        index: 1,
        y: 114,
        h: 38,
        diff: true,
        cells: [
          { step_id: 'h2', repo_index: 0, order: 2, lines: ['沿图向下走'], status: 'confirmed', x: 52, y: 114, w: 260, h: 38 },
          null,
        ],
      },
      {
        index: 2,
        y: 172,
        h: 38,
        diff: false,
        cells: [
          { step_id: 'h3', repo_index: 0, order: 3, lines: ['收集近邻'], status: 'confirmed', x: 52, y: 172, w: 260, h: 38 },
          { step_id: 'a3', repo_index: 1, order: 3, lines: ['返回近邻'], status: 'confirmed', x: 384, y: 172, w: 260, h: 38 },
        ],
      },
    ],
    edges: [
      { kind: 'next', repo_index: 0, source: 'h1', target: 'h2', d: 'M 182,94 V 114', label: null },
      { kind: 'next', repo_index: 0, source: 'h2', target: 'h3', d: 'M 182,152 V 172', label: null },
      { kind: 'next', repo_index: 1, source: 'a1', target: 'a3', d: 'M 514,94 V 172', label: null },
    ],
  },
}
