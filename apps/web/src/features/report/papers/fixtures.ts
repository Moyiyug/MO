import type { CardField, KeyNumber, PaperCard, PaperPick, PaperScoutResult } from '@/types'

export const HIDDEN_METHOD = 'HIDDEN_METHOD_PROSE'
export const HIDDEN_NUMBER = 'HIDDEN_NUMBER_99'

function field(text: string, quote: string, verified: boolean, section = 'method'): CardField {
  return { text, quote, section, verified }
}

function card(partial: Pick<PaperCard, 'paper_key' | 'title' | 'url'> & Partial<PaperCard>): PaperCard {
  return {
    card_version: 'paper-card-v1',
    year: null,
    venue: null,
    fulltext_kind: 'pdf',
    problem: null,
    method: null,
    rationale: null,
    setup: null,
    key_numbers: [],
    limitations: null,
    status: 'extracted',
    cost_tokens: 0,
    ...partial,
  }
}

const originalPick: PaperPick = {
  paper_key: 'arxiv:1603.09320',
  role: 'original',
  repo_url: 'https://github.com/nmslib/hnswlib',
  score: 0.91,
  reason: '仓库引用的原始论文',
  origin: 'repo_citation',
}

const surveyPick: PaperPick = {
  paper_key: 'doi:10.1145/survey',
  role: 'survey',
  repo_url: 'https://github.com/nmslib/hnswlib',
  score: 0.72,
  reason: '综述覆盖了近邻搜索',
  origin: 'keyword_search',
}

const benchmarkPick: PaperPick = {
  paper_key: 'arxiv:1807.05614',
  role: 'benchmark',
  repo_url: 'https://github.com/nmslib/hnswlib',
  score: 0.8,
  reason: '基准评测覆盖了这个算法',
  origin: 'citation_graph',
}

const hiddenNumber: KeyNumber = {
  metric: 'qps',
  value: HIDDEN_NUMBER,
  setting: 'secret bench',
  quote: 'not shown',
  verified: false,
}

export function samplePapers(): PaperScoutResult {
  return {
    schema_version: 'paper-scout-v1',
    status: 'ok',
    skip_reason: null,
    calls_used: 2,
    picks: [benchmarkPick, originalPick, surveyPick],
    cards: [
      card({
        paper_key: benchmarkPick.paper_key,
        title: 'ANN Benchmarks',
        year: 2018,
        venue: 'arXiv',
        url: 'https://arxiv.org/abs/1807.05614',
        fulltext_kind: 'pdf',
        problem: field('比较近邻检索的召回和速度', 'benchmark recall and speed across libraries', true, 'intro'),
        status: 'partial',
      }),
      card({
        paper_key: originalPick.paper_key,
        title: 'HNSW 原始论文',
        year: 2020,
        venue: 'IEEE TPAMI',
        url: 'https://arxiv.org/abs/1603.09320',
        fulltext_kind: 'pdf',
        problem: field('沿图保持长程连接', 'a navigable small world graph keeps long-range links', true, 'sec-4.2'),
        method: field(HIDDEN_METHOD, 'hidden method quote that is long enough', false, 'method'),
        rationale: field('用启发式选择邻居', 'the heuristic selects neighbors by distance', true, 'method'),
        key_numbers: [
          { metric: 'recall@10', value: '0.95', setting: 'SIFT1M', quote: 'recall at 10 is 0.95 on SIFT1M', verified: true },
          hiddenNumber,
        ],
        status: 'partial',
      }),
      card({
        paper_key: surveyPick.paper_key,
        title: 'ANN 综述',
        year: 2018,
        venue: 'ACM Computing Surveys',
        url: 'https://doi.org/10.1145/survey',
        fulltext_kind: 'abstract_only',
        problem: field('回顾近似近邻算法', 'this survey reviews approximate nearest neighbor search', true, 'abstract'),
        status: 'extracted',
      }),
    ],
    step_links: [],
    rejected_preview: [
      { title: 'Predatory ANN Journal', reason_code: 'low_quality_venue', reason_zh: '掠夺性期刊' },
    ],
    source_status: { openalex: 'ok', semantic_scholar: 'unavailable' },
    evidence_index: {},
  }
}

export function skippedPapers(): PaperScoutResult {
  return {
    schema_version: 'paper-scout-v1',
    status: 'skipped',
    skip_reason: '论文来源暂不可用',
    calls_used: 0,
    picks: [],
    cards: [],
    step_links: [],
    rejected_preview: [],
    source_status: { arxiv: 'unavailable', openalex: 'unavailable', semantic_scholar: 'unavailable', crossref: 'unavailable' },
    evidence_index: {},
  }
}
