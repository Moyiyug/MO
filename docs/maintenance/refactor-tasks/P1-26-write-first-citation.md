# P1-26 先写后引（write_first）

状态：已实施（2026-10-12，分支 `refactor/p1-write-first`，PR → `refactor/p1`）。

完整设计、调研链接、组件映射、配置与验收见
[`docs/maintenance/2026-10-12-write-first-citation-redesign.md`](../2026-10-12-write-first-citation-redesign.md)。

## 要点

- 代码：`services/write_first.py`（纯函数：E# 目录、解析、物化、去重、处置、分级、速读、费用估算）；
  `ReaderReadyReportPipeline._generate_write_first`；提示词 `prompts/reader_report/section_cited.v1.md`；
  模型 `NarrativeSectionCited`（格式宽容）；渲染器“速读”区；网关 `push_usage_sink` 收集 token 用量。
- 配置：`REPORT_FLOW`（默认 write_first）、`REPORT_WRITE_FIRST_MAX_CALLS`、`REPORT_WRITE_FIRST_MIN_SUPPORT_RATE`、
  `REPORT_BENCHMARK_SEARCH_MAX_QUERIES`。
- 测试：`tests/unit/test_write_first.py`、`tests/unit/test_write_first_pipeline.py`（`@pytest.mark.write_first`）。
  其余报告测试在 conftest 中默认 `REPORT_FLOW=legacy`。

## 与其他 P1 任务的关系

- P1-19：write_first 下由 `write_first.decide` 取代（三档与 D6 上限不变；D3 单句不再拦整份）。
- P1-20：write_first 下不再使用 bindings / prose_then_ids；legacy 保留。
- P1-16/17/18/21～24：原样复用。
- 后续：单章重新生成迁移到 write_first；legacy 稳定一段时间后可删除。
