# 开题知识地图：交互图谱方案对比（2026-10-23）

## 目标形态
有向图（多父多子 DAG），可缩放拖拽；节点按掌握状态着色；点开出题；答错转 Agent 讲解；
边区分先备 / 相关 / 并列；可选主题簇泳道。保持 M3+#2F4FD0，优先轻量。

## 候选对比

| 方案 | 体积/依赖 | 多父 DAG | 力导向/分层 | 与现栈契合 | 结论 |
|------|-----------|----------|-------------|------------|------|
| **React Flow + 自研分层** | 已有 `@xyflow/react` | ✅ | 最长路径分层 | 已用于知识地图 | **采用（主）** |
| **React Flow + elkjs** | 已有 `elkjs`（CallPath） | ✅ | ELK layered | 可复用 CallPath | **可选增强**；本期用自研分层+泳道，避免双布局异步复杂度 |
| Cytoscape.js | ~新依赖大 | ✅ | ✅ | 风格重、学习成本高 | 不做 |
| vis-network | 中 | ✅ | 力导向 | 非 React 一等公民 | 不做 |
| AntV G6 | 大 | ✅ | ✅ | 商业/包体重 | 不做 |
| MindMup / Obsidian 风格 | 产品形态参考 | — | — | 无直接 SDK | 参考交互：缩放、边类型图例 |
| Google KG / NotebookLM / Khan / OpenMAIC | 产品参考 | 技能树/导图 | — | 无 SDK | 参考：掌握着色、先备边、主题簇 |

## 结论
1. **不降级成单链**：后端 `build_knowledge_map` 支持 3–8 节点、多父 `prereqs`、`related`/`parallel`、`cluster`，并物化 `edges[]`。
2. **前端**：继续 React Flow；`collectMapEdges` + 分层布局 + cluster 泳道偏移；边样式区分三种关系；保留出题 / 答错 Agent。
3. **不引入** Cytoscape / G6 / 商业 SDK；边拥挤时已切异步 **elkjs layered**（仅 prereq 约束分层；related/parallel 仅绘边；cluster → partition；DOWN + 加宽 nodeSep/rankSep）。

## 教育产品对照
- Khan 技能树 → 掌握着色 + 先备边
- NotebookLM 导图 → 主题簇（cluster pill）
- Curriculum KG → 多父先备（非单链）
