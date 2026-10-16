import type { PaperScoutResult } from '@/types'

export const HIDDEN_METHOD = 'HIDDEN_METHOD_PROSE'
export const HIDDEN_NUMBER = 'HIDDEN_NUMBER_99'

const hnswlibGolden = {
  "calls_used": 3,
  "cards": [
    {
      "card_version": "paper-card-v1",
      "cost_tokens": 0,
      "fulltext_kind": "arxiv_html",
      "key_numbers": [
        {
          "metric": "recall@10",
          "quote": "Recall at 10 is 0.95 on the SIFT1M set.",
          "setting": "SIFT1M",
          "value": "0.95",
          "verified": true
        }
      ],
      "limitations": null,
      "method": {
        "quote": "We build a navigable small world for nearest neighbor search over stored vectors.",
        "section": "method",
        "text": "分层小世界图",
        "verified": true
      },
      "paper_key": "arxiv:1603.09320",
      "problem": {
        "quote": "A navigable small world graph keeps long-range links beyond the local neighborhood.",
        "section": "sec-4.2",
        "text": "沿图保持长程连接",
        "verified": true
      },
      "rationale": {
        "quote": "this sentence is not in the fixture text at all",
        "section": "method",
        "text": "HIDDEN_METHOD_PROSE",
        "verified": false
      },
      "setup": null,
      "status": "partial",
      "title": "Efficient and robust approximate nearest neighbor search using hierarchical navigable small world graphs",
      "url": "https://arxiv.org/abs/1603.09320",
      "venue": "IEEE TPAMI",
      "year": 2016
    },
    {
      "card_version": "paper-card-v1",
      "cost_tokens": 0,
      "fulltext_kind": "abstract_only",
      "key_numbers": [],
      "limitations": null,
      "method": {
        "quote": "The review groups graph indexes by how they keep long range links.",
        "section": "abstract",
        "text": "按图索引分组",
        "verified": true
      },
      "paper_key": "doi:10.1145/survey",
      "problem": {
        "quote": "This survey reviews approximate nearest neighbor search for large collections.",
        "section": "abstract",
        "text": "回顾近似近邻算法",
        "verified": true
      },
      "rationale": null,
      "setup": null,
      "status": "extracted",
      "title": "A survey of approximate nearest neighbor algorithms",
      "url": "https://doi.org/10.1145/survey",
      "venue": "ACM Computing Surveys",
      "year": 2019
    },
    {
      "card_version": "paper-card-v1",
      "cost_tokens": 0,
      "fulltext_kind": "arxiv_html",
      "key_numbers": [],
      "limitations": null,
      "method": {
        "quote": "We evaluate approximate nearest neighbor search indexes on recall and speed.",
        "section": "experiments",
        "text": "评测召回和速度",
        "verified": true
      },
      "paper_key": "arxiv:1807.05614",
      "problem": {
        "quote": "ANN benchmarks compare approximate nearest neighbor search under one protocol.",
        "section": "intro",
        "text": "统一协议比较近邻检索",
        "verified": true
      },
      "rationale": null,
      "setup": null,
      "status": "extracted",
      "title": "ANN-Benchmarks a benchmark of approximate nearest neighbor search",
      "url": "https://arxiv.org/abs/1807.05614",
      "venue": "SISAP",
      "year": 2018
    }
  ],
  "evidence_index": {
    "arxiv:1603.09320#card#method": "evidence",
    "arxiv:1603.09320#card#number-0": "evidence",
    "arxiv:1603.09320#card#problem": "evidence",
    "arxiv:1807.05614#card#method": "evidence",
    "arxiv:1807.05614#card#problem": "evidence",
    "doi:10.1145/survey#card#method": "evidence",
    "doi:10.1145/survey#card#problem": "evidence"
  },
  "picks": [
    {
      "origin": "repo_citation",
      "paper_key": "arxiv:1603.09320",
      "reason": "原始论文：仓库 README.md 第 3 行直接引用；标题含 efficient；IEEE TPAMI 2016，年均被引 727 次",
      "repo_url": "https://github.com/nmslib/hnswlib",
      "role": "original",
      "score": 0.8
    },
    {
      "origin": "citation_graph",
      "paper_key": "doi:10.1145/survey",
      "reason": "综述：被仓库原始论文引用；标题含 approximate；ACM Computing Surveys 2019，年均被引 500 次",
      "repo_url": "https://github.com/nmslib/hnswlib",
      "role": "survey",
      "score": 0.93
    },
    {
      "origin": "citation_graph",
      "paper_key": "arxiv:1807.05614",
      "reason": "基准评测：被仓库原始论文引用；标题含 approximate；SISAP 2018，年均被引 333 次",
      "repo_url": "https://github.com/nmslib/hnswlib",
      "role": "benchmark",
      "score": 0.77
    }
  ],
  "rejected_preview": [
    {
      "reason_code": "low_quality_venue",
      "reason_zh": "发表渠道质量存疑",
      "title": "Predatory ANN Journal"
    },
    {
      "reason_code": "retracted",
      "reason_zh": "已撤稿",
      "title": "Withdrawn photo labeling note"
    },
    {
      "reason_code": "off_topic",
      "reason_zh": "和仓库主题无关",
      "title": "Image classification with convolutional nets"
    }
  ],
  "schema_version": "paper-scout-v1",
  "skip_reason": null,
  "source_status": {
    "arxiv": "ok",
    "crossref": "ok",
    "openalex": "ok",
    "semantic_scholar": "unavailable"
  },
  "status": "partial",
  "step_links": []
} satisfies PaperScoutResult

const offlineGolden = {
  "calls_used": 0,
  "cards": [],
  "evidence_index": {},
  "picks": [],
  "rejected_preview": [],
  "schema_version": "paper-scout-v1",
  "skip_reason": "论文来源暂不可用",
  "source_status": {
    "arxiv": "unavailable",
    "crossref": "unavailable",
    "openalex": "unavailable",
    "semantic_scholar": "unavailable"
  },
  "status": "skipped",
  "step_links": []
} satisfies PaperScoutResult

export function samplePapers(): PaperScoutResult {
  return structuredClone(hnswlibGolden)
}

export function skippedPapers(): PaperScoutResult {
  return structuredClone(offlineGolden)
}
