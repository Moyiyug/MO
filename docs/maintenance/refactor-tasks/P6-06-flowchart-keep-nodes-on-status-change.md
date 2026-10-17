# P6-06 流程图稳定性：状态变化时不再整体替换节点

> 对应建议 2 的"绕开消失"前置修复，也是流程图迁移方案第一步。前置：P6-05。规模：S（1 个提交）。
> **不改布局算法、不换库、不改外观。** 只改"状态变化时怎么更新节点"。

## 1. 目标
工作流页收到每个 SSE 事件后，流程图只更新受影响节点的 `data`，保留每个节点已测量的尺寸（`measured`/`width`/`height`）和位置；不再 `setNodes(全新数组)`。这样 `@xyflow/react` 不会因为节点被当作"新节点"而重新测量、在测量期间把它们设成 `visibility: hidden`（也就是"流程图在部分节点成功后消失"的推测根因，**尚未在真实环境复现，需要手动验证**）。

## 2. 背景（已核对）
- `features/workflow/WorkflowView.tsx`：
  ```tsx
  const graph = useMemo(() => (plan ? buildStepGraph(plan.proposed_steps, nodeStatuses) : { nodes: [], edges: [] }), [nodeStatuses, plan])
  const [nodes, setNodes, onNodesChange] = useNodesState(graph.nodes)
  useEffect(() => { setNodes(graph.nodes); setEdges(graph.edges) }, [graph, setEdges, setNodes])
  ```
  `nodeStatuses` 每来一个事件就是新对象 → `graph` 重算 → 所有节点对象被替换（没有 `measured`）。
- `features/workflow/buildGraph.ts`：`buildStepGraph(steps, statusMap)` 同时算位置（`getJourneyPosition`）和状态（`displayStatus`）。
- `features/workflow/WorkflowView.test.tsx` 把 `@xyflow/react` 整体 mock 了：`useNodesState: (initial) => [initial, vi.fn(), vi.fn()]`。所以 `setNodes` 在测试里是 `vi.fn()`，不要依赖它的返回值。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/workflow/buildGraph.ts` | 新增并导出 `mergeGraphNodes`、`mergeGraphEdges` |
| `apps/web/src/features/workflow/buildGraph.test.ts` | 新建 |
| `apps/web/src/features/workflow/WorkflowView.tsx` | effect 改成函数式更新 |

## 4. 步骤（提交 1）
1. `buildGraph.ts` 末尾新增：
```ts
/** 只更新 data（和结构变化的节点）；保留 prev 里已有的 measured/width/height/position/selected。 */
export function mergeGraphNodes(prev: Node<StepNodeData>[], next: Node<StepNodeData>[]): Node<StepNodeData>[] {
  const prevById = new Map(prev.map((node) => [node.id, node]))
  return next.map((node) => {
    const old = prevById.get(node.id)
    if (!old) return node
    const sameData =
      old.data.displayStatus === node.data.displayStatus &&
      old.data.label === node.data.label &&
      old.data.step === node.data.step
    return sameData ? old : { ...old, data: node.data }
  })
}

export function mergeGraphEdges(prev: Edge[], next: Edge[]): Edge[] {
  const prevById = new Map(prev.map((edge) => [edge.id, edge]))
  return next.map((edge) => {
    const old = prevById.get(edge.id)
    return old && old.animated === edge.animated && old.style?.strokeWidth === edge.style?.strokeWidth ? old : edge
  })
}
```
   说明：`sameData` 为真时**返回旧对象引用**（连引用都不变，React 不会重渲染该节点）。位置用旧的，因为用户可能拖动过；新节点（旧里没有）才用新算的位置。
2. `WorkflowView.tsx`：把
```tsx
  useEffect(() => { setNodes(graph.nodes); setEdges(graph.edges) }, [graph, setEdges, setNodes])
```
   改为
```tsx
  useEffect(() => {
    setNodes((prev) => mergeGraphNodes(prev, graph.nodes))
    setEdges((prev) => mergeGraphEdges(prev, graph.edges))
  }, [graph, setEdges, setNodes])
```
   并在顶部 `import { buildStepGraph, mergeGraphEdges, mergeGraphNodes, stepStatusToDisplayStatus } from './buildGraph'`。
3. `StepNode.tsx` 已经 `memo`，**不要改**。
4. 同一个 effect 之外，`fitView` 的 effect（"每个节点数量只适配一次"）**保持不变**。
5. 新建 `buildGraph.test.ts`：
   - 造 2 个 `PlanStep`（用 `buildStepGraph` 生成 `prev`），给 `prev[0]` 手动加 `measured: { width: 200, height: 90 }`、`position: { x: 5, y: 7 }`；再用 `statusMap = { [prev[0].id]: 'running' }` 生成 `next`。
   - 断言 `mergeGraphNodes(prev, next)[0]`：`data.displayStatus === 'running'`，`measured` 仍在，`position` 仍是 `{x:5,y:7}`。
   - 断言未变化的节点（第二个）与 `prev[1]` 是**同一个引用**（`toBe`）。
   - 断言 `next` 里多出新节点时，新节点被原样加入。
   - 断言 `mergeGraphEdges`：`animated` 没变的边返回旧引用。
6. `WorkflowView.test.tsx` 不需要改（mock 的 `setNodes` 是 `vi.fn()`）；若 `tsc` 报 `setNodes` 参数类型问题，用 `useNodesState<Node<StepNodeData>>(graph.nodes)` 给泛型。

## 5. 不要碰
`getJourneyPosition`、`orderedStepsByDependency`（布局留给 P6-18）；`StepNode.tsx`；SSE 订阅 effect；不要加 `key` 变化来强制重挂载。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/workflow/buildGraph.test.ts src/features/workflow/WorkflowView.test.tsx src/features/workflow/WorkflowProgress.test.tsx
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/workflow
```
手动（需要真实后端，或 `WorkflowView.test.tsx` 里的假事件）：
- [ ] 开始执行后，每个节点变为运行中/完成时，流程图一直可见，没有闪烁或消失。
- [ ] 手动拖动一个节点后，后续状态变化不会把它弹回原位。
- [ ] 如果仍能复现消失：记下复现步骤，**不要**继续改，报告给负责人。

## 7. 验收
§6 通过；新测试证明"未变化节点引用不变、`measured` 保留"。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-06：按 docs/maintenance/refactor-tasks/P6-06-flowchart-keep-nodes-on-status-change.md 在 buildGraph.ts 增加 mergeGraphNodes/mergeGraphEdges，并在 WorkflowView.tsx 用函数式 setNodes/setEdges。只跑 §6。提交 "P6-06: keep measured nodes when workflow status changes".
```
