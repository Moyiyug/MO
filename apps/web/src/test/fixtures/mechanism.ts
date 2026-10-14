import type { MechanismExplainer, MechanismFigure } from '@/types'

/** Same good-replay input as the backend e2e goldens: hnswlib beside faiss. */
export const mechanismFixture = {
  "explainer": {
    "schema_version": "mechanism-v1",
    "repos": [
      {
        "source_uri": "https://example.com/hnswlib",
        "repo_name": "hnswlib",
        "snapshot_ref": "ref",
        "languages": [
          "cpp"
        ],
        "binding_kind": "pybind11",
        "one_line": "先完成入口再进入下一步",
        "signature_map": "hnswlib/hnswalg.h:\n  class HierarchicalNSW\n  void addPoint(const void* data_point, int label)\n  void searchKnn(const void* query_data, int k)\n  int getRandomLevel(double reverse_size)\n  void searchBaseLayer(const void* data_point, int level)\npython_bindings/bindings.cpp:\n  PYBIND11_MODULE(hnswlib, m)\n  class Index\n  void addItems(const void* data)\n  void knnQuery(const void* query_data, int k)\npython_bindings/bindings.h:\n  class IndexBase",
        "paths": [
          {
            "path_id": "build",
            "phase": "build",
            "title": "建索引",
            "entry": {
              "path": "python_bindings/bindings.cpp",
              "start_line": 4,
              "end_line": 4,
              "symbol": "add_items",
              "language": "cpp"
            },
            "steps": [
              {
                "step_id": "hnswlib:build:1",
                "order": 1,
                "phase": "build",
                "title": "完成当前调用",
                "what": "这一步完成当前函数的工作。",
                "inputs": [
                  "输入数据"
                ],
                "outputs": [
                  "处理结果"
                ],
                "why": "因为要先完成这一步才能继续",
                "params": [],
                "locations": [
                  {
                    "path": "python_bindings/bindings.cpp",
                    "start_line": 4,
                    "end_line": 4,
                    "symbol": "add_items",
                    "language": "cpp"
                  },
                  {
                    "path": "python_bindings/bindings.cpp",
                    "start_line": 11,
                    "end_line": 13,
                    "symbol": "Index::addItems",
                    "language": "cpp"
                  },
                  {
                    "path": "hnswlib/hnswalg.h",
                    "start_line": 5,
                    "end_line": 7,
                    "symbol": "HierarchicalNSW::addPoint",
                    "language": "cpp"
                  },
                  {
                    "path": "hnswlib/hnswalg.h",
                    "start_line": 14,
                    "end_line": 14,
                    "symbol": "HierarchicalNSW::searchBaseLayer",
                    "language": "cpp"
                  }
                ],
                "evidence_ids": [
                  "ev-1",
                  "ev-2",
                  "ev-3",
                  "ev-4"
                ],
                "status": "confirmed",
                "note": null
              }
            ],
            "edges": [],
            "analogy": "像整理书架再取书",
            "uncovered": []
          },
          {
            "path_id": "query",
            "phase": "query",
            "title": "查询",
            "entry": {
              "path": "python_bindings/bindings.cpp",
              "start_line": 5,
              "end_line": 5,
              "symbol": "knn_query",
              "language": "cpp"
            },
            "steps": [
              {
                "step_id": "hnswlib:query:1",
                "order": 1,
                "phase": "query",
                "title": "完成当前调用",
                "what": "这一步完成当前函数的工作。",
                "inputs": [
                  "输入数据"
                ],
                "outputs": [
                  "处理结果"
                ],
                "why": "因为要先完成这一步才能继续",
                "params": [],
                "locations": [
                  {
                    "path": "python_bindings/bindings.cpp",
                    "start_line": 5,
                    "end_line": 5,
                    "symbol": "knn_query",
                    "language": "cpp"
                  },
                  {
                    "path": "python_bindings/bindings.cpp",
                    "start_line": 14,
                    "end_line": 16,
                    "symbol": "Index::knnQuery",
                    "language": "cpp"
                  },
                  {
                    "path": "hnswlib/hnswalg.h",
                    "start_line": 8,
                    "end_line": 10,
                    "symbol": "HierarchicalNSW::searchKnn",
                    "language": "cpp"
                  },
                  {
                    "path": "hnswlib/hnswalg.h",
                    "start_line": 14,
                    "end_line": 14,
                    "symbol": "HierarchicalNSW::searchBaseLayer",
                    "language": "cpp"
                  }
                ],
                "evidence_ids": [
                  "ev-5",
                  "ev-6",
                  "ev-7",
                  "ev-8"
                ],
                "status": "confirmed",
                "note": null
              }
            ],
            "edges": [],
            "analogy": "像整理书架再取书",
            "uncovered": []
          }
        ],
        "params": [],
        "highlights": [],
        "misconceptions": [],
        "coverage": {
          "files_read": 2,
          "functions_traced": 8,
          "llm_calls": 3,
          "cost_tokens": {
            "prompt": 0,
            "completion": 0
          },
          "capped": false
        },
        "status": "ok",
        "skip_reason": null,
        "size_note": null
      },
      {
        "source_uri": "https://example.com/faiss",
        "repo_name": "faiss",
        "snapshot_ref": "ref",
        "languages": [
          "cpp",
          "other"
        ],
        "binding_kind": "swig",
        "one_line": null,
        "signature_map": "faiss/Index.h:\n  struct Index\nfaiss/IndexFlat.cpp:\n  void IndexFlat::add(int n, const float* x)\n  void IndexFlat::search(int n, const float* x, int k, float* distances, int* labels)\nfaiss/IndexIVF.cpp:\n  void IndexIVF::add(int n, const float* x)\n  void IndexIVF::search(int n, const float* x, int k, float* distances, int* labels)\nfaiss/index_factory.cpp:\n  Index* index_factory(int d, const char* description)",
        "paths": [
          {
            "path_id": "build",
            "phase": "build",
            "title": "建索引",
            "entry": {
              "path": "faiss/IndexFlat.cpp",
              "start_line": 2,
              "end_line": 2,
              "symbol": "IndexFlat::add",
              "language": "cpp"
            },
            "steps": [
              {
                "step_id": "faiss:build:1",
                "order": 1,
                "phase": "build",
                "title": "完成当前调用",
                "what": "这一步完成当前函数的工作。",
                "inputs": [
                  "输入数据"
                ],
                "outputs": [
                  "处理结果"
                ],
                "why": "因为要先完成这一步才能继续",
                "params": [],
                "locations": [
                  {
                    "path": "faiss/IndexFlat.cpp",
                    "start_line": 2,
                    "end_line": 2,
                    "symbol": "IndexFlat::add",
                    "language": "cpp"
                  },
                  {
                    "path": "faiss/IndexIVF.cpp",
                    "start_line": 2,
                    "end_line": 2,
                    "symbol": "IndexIVF::add",
                    "language": "cpp"
                  }
                ],
                "evidence_ids": [
                  "ev-1",
                  "ev-2"
                ],
                "status": "unconfirmed",
                "note": null
              }
            ],
            "edges": [],
            "analogy": "像整理书架再取书",
            "uncovered": []
          },
          {
            "path_id": "query",
            "phase": "query",
            "title": "查询",
            "entry": {
              "path": "faiss/IndexFlat.cpp",
              "start_line": 3,
              "end_line": 3,
              "symbol": "IndexFlat::search",
              "language": "cpp"
            },
            "steps": [
              {
                "step_id": "faiss:query:1",
                "order": 1,
                "phase": "query",
                "title": "完成当前调用",
                "what": "这一步完成当前函数的工作。",
                "inputs": [
                  "输入数据"
                ],
                "outputs": [
                  "处理结果"
                ],
                "why": "因为要先完成这一步才能继续",
                "params": [],
                "locations": [
                  {
                    "path": "faiss/IndexFlat.cpp",
                    "start_line": 3,
                    "end_line": 3,
                    "symbol": "IndexFlat::search",
                    "language": "cpp"
                  },
                  {
                    "path": "faiss/IndexIVF.cpp",
                    "start_line": 3,
                    "end_line": 3,
                    "symbol": "IndexIVF::search",
                    "language": "cpp"
                  }
                ],
                "evidence_ids": [
                  "ev-3",
                  "ev-4"
                ],
                "status": "unconfirmed",
                "note": null
              }
            ],
            "edges": [],
            "analogy": "像整理书架再取书",
            "uncovered": []
          }
        ],
        "params": [],
        "highlights": [],
        "misconceptions": [],
        "coverage": {
          "files_read": 2,
          "functions_traced": 4,
          "llm_calls": 2,
          "cost_tokens": {
            "prompt": 0,
            "completion": 0
          },
          "capped": false
        },
        "status": "ok",
        "skip_reason": null,
        "size_note": null
      }
    ],
    "alignments": [
      {
        "phase": "build",
        "step_pairs": [
          [
            "hnswlib:build:1",
            "faiss:build:1"
          ]
        ],
        "note": "实现语言/绑定方式不同，步骤粒度可能不一致"
      },
      {
        "phase": "query",
        "step_pairs": [
          [
            "hnswlib:query:1",
            "faiss:query:1"
          ]
        ],
        "note": "实现语言/绑定方式不同，步骤粒度可能不一致"
      }
    ],
    "generated_at": null
  },
  "mechanism_figures": [
    {
      "phase": "build",
      "layout": {
        "figure_id": "fig-4-1",
        "number": "图 4-1",
        "caption": "hnswlib 与 faiss：建索引流程",
        "columns": [
          "hnswlib",
          "faiss"
        ],
        "width": 692,
        "height": 146,
        "rows": [
          {
            "index": 0,
            "y": 56,
            "h": 38,
            "cells": [
              {
                "step_id": "hnswlib:build:1",
                "repo_index": 0,
                "order": 1,
                "lines": [
                  "完成当前调用"
                ],
                "status": "confirmed",
                "x": 52,
                "y": 56,
                "w": 260,
                "h": 38
              },
              {
                "step_id": "faiss:build:1",
                "repo_index": 1,
                "order": 1,
                "lines": [
                  "完成当前调用（未确认）"
                ],
                "status": "unconfirmed",
                "x": 384,
                "y": 56,
                "w": 260,
                "h": 38
              }
            ],
            "diff": true
          }
        ],
        "edges": [],
        "desc": "左栏 hnswlib 共 1 步：1 完成当前调用。右栏 faiss 共 1 步：1 完成当前调用（未确认）。第 1 行两者不同：确认程度不同。"
      },
      "svg": "<svg aria-labelledby=\"fig-4-1-title fig-4-1-desc\" font-family=\"&apos;Noto Sans SC&apos;,&apos;PingFang SC&apos;,&apos;Microsoft YaHei&apos;,sans-serif\" font-size=\"13\" height=\"146\" role=\"img\" viewBox=\"0 0 692 146\" width=\"692\" xmlns=\"http://www.w3.org/2000/svg\">\n  <title id=\"fig-4-1-title\">图 4-1 hnswlib 与 faiss：建索引流程</title>\n  <desc id=\"fig-4-1-desc\">左栏 hnswlib 共 1 步：1 完成当前调用。右栏 faiss 共 1 步：1 完成当前调用（未确认）。第 1 行两者不同：确认程度不同。</desc>\n  <defs>\n    <marker id=\"fig-4-1-arrow\" markerHeight=\"6\" markerWidth=\"6\" orient=\"auto\" refX=\"6\" refY=\"3\" viewBox=\"0 0 6 6\">\n      <path d=\"M0,0 L6,3 L0,6 Z\" fill=\"#9aa5b1\"/>\n    </marker>\n  </defs>\n  <g class=\"mo-fig-header\">\n    <text fill=\"#1f2933\" font-size=\"13\" font-weight=\"700\" x=\"64\" y=\"46\">hnswlib</text>\n    <text fill=\"#1f2933\" font-size=\"13\" font-weight=\"700\" x=\"396\" y=\"46\">faiss</text>\n  </g>\n  <g class=\"mo-fig-rows\">\n    <g class=\"mo-fig-row\" data-diff=\"true\" data-row=\"0\">\n      <rect class=\"mo-fig-diffband\" fill=\"#fbf3e0\" height=\"38\" width=\"692\" x=\"0\" y=\"56\"/>\n      <text class=\"mo-fig-diffmark\" fill=\"#9a6b16\" font-size=\"13\" x=\"40\" y=\"79\">≠</text>\n      <text class=\"mo-fig-rowno\" fill=\"#6b7280\" font-size=\"13\" x=\"26\" y=\"79\">1</text>\n      <g class=\"mo-fig-step\" data-status=\"confirmed\" data-step-id=\"hnswlib:build:1\">\n        <rect fill=\"#ffffff\" height=\"38\" rx=\"4\" stroke=\"#1f2933\" stroke-width=\"1.25\" width=\"260\" x=\"52\" y=\"56\"/>\n        <circle cx=\"72\" cy=\"75\" fill=\"#2f5d8a\" r=\"8\"/>\n        <text fill=\"#ffffff\" font-size=\"11\" text-anchor=\"middle\" x=\"72\" y=\"79\">1</text>\n        <text fill=\"#1f2933\" font-size=\"13\" x=\"88\" y=\"79\">\n          <tspan dy=\"0\" x=\"88\">完成当前调用</tspan>\n        </text>\n      </g>\n      <g class=\"mo-fig-step\" data-status=\"unconfirmed\" data-step-id=\"faiss:build:1\">\n        <rect fill=\"#ffffff\" height=\"38\" rx=\"4\" stroke=\"#1f2933\" stroke-dasharray=\"4 3\" stroke-width=\"1.25\" width=\"260\" x=\"384\" y=\"56\"/>\n        <circle cx=\"404\" cy=\"75\" fill=\"#2f5d8a\" r=\"8\"/>\n        <text fill=\"#ffffff\" font-size=\"11\" text-anchor=\"middle\" x=\"404\" y=\"79\">1</text>\n        <text fill=\"#1f2933\" font-size=\"13\" x=\"420\" y=\"79\">\n          <tspan dy=\"0\" x=\"420\">完成当前调用（未确认）</tspan>\n        </text>\n      </g>\n    </g>\n  </g>\n  <g class=\"mo-fig-edges\"/>\n  <g class=\"mo-fig-legend\">\n    <text fill=\"#6b7280\" font-size=\"12\" x=\"24\" y=\"114\">── 实线框 已确认　┄ 虚线框 未确认　灰框 仅定位　▒ 差异行</text>\n  </g>\n</svg>\n"
    },
    {
      "phase": "query",
      "layout": {
        "figure_id": "fig-4-2",
        "number": "图 4-2",
        "caption": "hnswlib 与 faiss：查询流程",
        "columns": [
          "hnswlib",
          "faiss"
        ],
        "width": 692,
        "height": 146,
        "rows": [
          {
            "index": 0,
            "y": 56,
            "h": 38,
            "cells": [
              {
                "step_id": "hnswlib:query:1",
                "repo_index": 0,
                "order": 1,
                "lines": [
                  "完成当前调用"
                ],
                "status": "confirmed",
                "x": 52,
                "y": 56,
                "w": 260,
                "h": 38
              },
              {
                "step_id": "faiss:query:1",
                "repo_index": 1,
                "order": 1,
                "lines": [
                  "完成当前调用（未确认）"
                ],
                "status": "unconfirmed",
                "x": 384,
                "y": 56,
                "w": 260,
                "h": 38
              }
            ],
            "diff": true
          }
        ],
        "edges": [],
        "desc": "左栏 hnswlib 共 1 步：1 完成当前调用。右栏 faiss 共 1 步：1 完成当前调用（未确认）。第 1 行两者不同：确认程度不同。"
      },
      "svg": "<svg aria-labelledby=\"fig-4-2-title fig-4-2-desc\" font-family=\"&apos;Noto Sans SC&apos;,&apos;PingFang SC&apos;,&apos;Microsoft YaHei&apos;,sans-serif\" font-size=\"13\" height=\"146\" role=\"img\" viewBox=\"0 0 692 146\" width=\"692\" xmlns=\"http://www.w3.org/2000/svg\">\n  <title id=\"fig-4-2-title\">图 4-2 hnswlib 与 faiss：查询流程</title>\n  <desc id=\"fig-4-2-desc\">左栏 hnswlib 共 1 步：1 完成当前调用。右栏 faiss 共 1 步：1 完成当前调用（未确认）。第 1 行两者不同：确认程度不同。</desc>\n  <defs>\n    <marker id=\"fig-4-2-arrow\" markerHeight=\"6\" markerWidth=\"6\" orient=\"auto\" refX=\"6\" refY=\"3\" viewBox=\"0 0 6 6\">\n      <path d=\"M0,0 L6,3 L0,6 Z\" fill=\"#9aa5b1\"/>\n    </marker>\n  </defs>\n  <g class=\"mo-fig-header\">\n    <text fill=\"#1f2933\" font-size=\"13\" font-weight=\"700\" x=\"64\" y=\"46\">hnswlib</text>\n    <text fill=\"#1f2933\" font-size=\"13\" font-weight=\"700\" x=\"396\" y=\"46\">faiss</text>\n  </g>\n  <g class=\"mo-fig-rows\">\n    <g class=\"mo-fig-row\" data-diff=\"true\" data-row=\"0\">\n      <rect class=\"mo-fig-diffband\" fill=\"#fbf3e0\" height=\"38\" width=\"692\" x=\"0\" y=\"56\"/>\n      <text class=\"mo-fig-diffmark\" fill=\"#9a6b16\" font-size=\"13\" x=\"40\" y=\"79\">≠</text>\n      <text class=\"mo-fig-rowno\" fill=\"#6b7280\" font-size=\"13\" x=\"26\" y=\"79\">1</text>\n      <g class=\"mo-fig-step\" data-status=\"confirmed\" data-step-id=\"hnswlib:query:1\">\n        <rect fill=\"#ffffff\" height=\"38\" rx=\"4\" stroke=\"#1f2933\" stroke-width=\"1.25\" width=\"260\" x=\"52\" y=\"56\"/>\n        <circle cx=\"72\" cy=\"75\" fill=\"#2f5d8a\" r=\"8\"/>\n        <text fill=\"#ffffff\" font-size=\"11\" text-anchor=\"middle\" x=\"72\" y=\"79\">1</text>\n        <text fill=\"#1f2933\" font-size=\"13\" x=\"88\" y=\"79\">\n          <tspan dy=\"0\" x=\"88\">完成当前调用</tspan>\n        </text>\n      </g>\n      <g class=\"mo-fig-step\" data-status=\"unconfirmed\" data-step-id=\"faiss:query:1\">\n        <rect fill=\"#ffffff\" height=\"38\" rx=\"4\" stroke=\"#1f2933\" stroke-dasharray=\"4 3\" stroke-width=\"1.25\" width=\"260\" x=\"384\" y=\"56\"/>\n        <circle cx=\"404\" cy=\"75\" fill=\"#2f5d8a\" r=\"8\"/>\n        <text fill=\"#ffffff\" font-size=\"11\" text-anchor=\"middle\" x=\"404\" y=\"79\">1</text>\n        <text fill=\"#1f2933\" font-size=\"13\" x=\"420\" y=\"79\">\n          <tspan dy=\"0\" x=\"420\">完成当前调用（未确认）</tspan>\n        </text>\n      </g>\n    </g>\n  </g>\n  <g class=\"mo-fig-edges\"/>\n  <g class=\"mo-fig-legend\">\n    <text fill=\"#6b7280\" font-size=\"12\" x=\"24\" y=\"114\">── 实线框 已确认　┄ 虚线框 未确认　灰框 仅定位　▒ 差异行</text>\n  </g>\n</svg>\n"
    }
  ]
} satisfies {
  explainer: MechanismExplainer
  mechanism_figures: MechanismFigure[]
}

export const mechanismExplainer: MechanismExplainer = mechanismFixture.explainer
export const mechanismFigures: MechanismFigure[] = mechanismFixture.mechanism_figures
