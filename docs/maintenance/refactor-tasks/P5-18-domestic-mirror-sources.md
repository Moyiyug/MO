# P5-18 国内镜像来源（后续步骤，暂不实施）

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：R4、设计 §11 第 4 条。前置：P5-17 验收通过，且**负责人确认了可用的镜像地址**。规模：S～M。
> **在负责人确认镜像地址之前不要动手。**

## 1. 目标
在来源层（P5-02）加国内可访问的来源，作为国外直连不可用时的替补，不改上层任何逻辑。

## 2. 做法
- 每个镜像是一个新的 `PaperSource` 子类，注册名如 `"arxiv_mirror"`，地址来自设置 `paper_scout_mirror_urls: dict[str, str]`（默认空 = 不启用）。
- 镜像只实现它真正支持的方法（多数只能取元数据和 PDF），其余返回空。
- `paper_scout_sources` 的顺序决定优先级，例如 `["arxiv","arxiv_mirror","openalex",...]`：主源 `probe` 失败时 `SourceRegistry.first` 自动用镜像。
- 镜像返回的记录 `sources` 写镜像名，报告来源状态里单独列出。
- 全文校验不变：quote 仍然要在镜像下载的全文里找到。

## 3. 测试
同 P5-03：respx 模拟镜像地址；加一个"主源不可用 → 镜像补上"的端到端用例。

## 4. 需要负责人提供
- 具体镜像地址和使用条款；是否需要账号或 key（key 只放环境变量）。
