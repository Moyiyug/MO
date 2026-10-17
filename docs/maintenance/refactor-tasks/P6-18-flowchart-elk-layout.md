# P6-18 流程图：elkjs 自动布局（懒加载、放 Web Worker）

> 对应流程图迁移方案。前置：P6-08（流程图已是懒加载可选视图）、P6-06。规模：M（1 个提交）。**唯一允许新增 npm 依赖的任务。**
> 这是**可选的收尾任务**：P6-08 之后流程图已经不是主视图。如果负责人没有要求，可以不做。

## 1. 目标
用 `elkjs` 的分层布局（从左到右）替换 `buildGraph.ts` 里手写的 `getJourneyPosition` 坐标；布局在 Web Worker 里算，只在用户打开流程图时才加载；布局失败时退回现有手写坐标。

## 2. 背景（已核对）
- `features/workflow/buildGraph.ts`：`getJourneyPosition(index, total)`（每行 3–4 个、交错偏移）、`buildStepGraph(steps, statusMap)`、P6-06 的 `mergeGraphNodes`；节点大小由 `StepNode` 决定（`min-w-[200px] max-w-[240px]`）。
- `package.json` 里**没有** `elkjs`（已确认）；构建工具是 Vite 8（`vite.config.ts` 用 `rolldownOptions`，有 `codeSplitting` 分组配置）。
- 流程图组件：P6-08 新建的 `features/workflow/WorkflowFlowchart.tsx`（`export default`，由 `WorkflowView` 懒加载）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/package.json`、`package-lock.json` | 新增依赖 `elkjs` |
| `apps/web/src/features/workflow/elkLayout.ts` | 新建 |
| `apps/web/src/features/workflow/elkLayout.test.ts` | 新建 |
| `apps/web/src/features/workflow/WorkflowFlowchart.tsx` | 布局完成后设置节点位置 |
| `apps/web/src/features/workflow/WorkflowFlowchart.test.tsx` | 加用例 |

## 4. 步骤
1. 安装：`cd apps/web && npm install elkjs`（需要网络；只提交 `package.json` 与 `package-lock.json` 的变化）。
2. `elkLayout.ts`：
```ts
export interface LayoutInput { nodes: Array<{ id: string; width: number; height: number }>; edges: Array<{ id: string; source: string; target: string }> }
export type LayoutResult = Record<string, { x: number; y: number }>
export async function computeElkLayout(input: LayoutInput): Promise<LayoutResult>
export function fallbackLayout(input: LayoutInput): LayoutResult   // 退回：沿用 getJourneyPosition（需要从 buildGraph.ts 导出它）
```
   - 动态引入：`const { default: ELK } = await import('elkjs/lib/elk.bundled.js')`（先用打包版；如果后续要放 Worker，见第 4 步）。
   - 图选项：`{ 'elk.algorithm': 'layered', 'elk.direction': 'RIGHT', 'elk.layered.spacing.nodeNodeBetweenLayers': '80', 'elk.spacing.nodeNode': '40' }`；子节点用 `width/height`；边用 `sources/targets`。
   - 返回每个子节点的 `x,y`。出错或超时（`Promise.race` 3 秒）时返回 `fallbackLayout(input)`。
3. 同时在 `buildGraph.ts` 里把 `getJourneyPosition` 加 `export`（唯一改动）。
4. **Worker（可选，先做完 2–3 并通过测试，再做）**：`elkjs` 官方提供 `elkjs/lib/elk-api.js` 与 `elkjs/lib/elk-worker.min.js`。写法：
```ts
const { default: ELK } = await import('elkjs/lib/elk-api.js')
const elk = new ELK({ workerFactory: () => new Worker(new URL('elkjs/lib/elk-worker.min.js', import.meta.url), { type: 'classic' }) })
```
   > **不确定**：Vite 8 / rolldown 对 `new URL(..., import.meta.url)` 的 Worker 处理要在本机 `npm run build` 和 `npm run dev` 都实际验证；任何一个失败就**回退到第 2 步的打包版（主线程）**，并在提交信息里说明。不要为了 Worker 改 `vite.config.ts`。
5. `WorkflowFlowchart.tsx`：
   - 节点结构（id 集合）变化时才重新布局：`const structureKey = steps.map(s => s.node_id).join('|') + '#' + 依赖边列表.join('|')`；`useEffect` 依赖 `structureKey`，状态变化**不触发**重新布局。
   - 布局前所有节点用 `buildStepGraph` 的手写位置先渲染（保证立刻有图）；布局返回后用 `setNodes(prev => prev.map(n => ({ ...n, position: result[n.id] ?? n.position })))`，并在下一帧 `fitView({ padding: 0.24 })` 一次。
   - 组件卸载或 `structureKey` 变化时丢弃过期的布局结果（`let cancelled = false`）。
   - 节点尺寸：`width: 220, height: 96`（`StepNode` 近似尺寸；不必精确）。
6. 测试：
   - `elkLayout.test.ts`：`vi.mock('elkjs/lib/elk.bundled.js', ...)` 返回假 `ELK`（`layout` 给每个节点按序号返回 `{x: i*300, y: 0}`）→ `computeElkLayout` 返回这些坐标；假 `layout` 抛错 → 返回 `fallbackLayout` 的结果；3 秒超时路径用 `vi.useFakeTimers()` 验证。
   - `WorkflowFlowchart.test.tsx`：mock `./elkLayout`，断言布局只在节点结构变化时调用，状态变化时不调用。

## 5. 不要碰
`StepNode.tsx`、`WorkflowView.tsx`、`vite.config.ts`；不要引入 `dagre` 或其它布局库；不要把 `elkjs` 静态 import 到主包（必须动态 import，保证首屏不变大）。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/workflow
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/workflow
npm run build        # 确认构建通过，并记录 dist 里 elk 相关 chunk 的大小，写进提交信息
```
手动：
- [ ] 打开"查看依赖关系"，节点从左到右按依赖分层排列，没有重叠。
- [ ] 执行中状态变化，节点位置不跳动。
- [ ] 断网/脚本加载失败时仍然显示手写布局的流程图。

## 7. 验收
§6 通过；首屏（不点流程图）的网络请求里没有 elk 脚本。

## 8. 回滚
`git revert`（包含 lock 文件）。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-18：按 docs/maintenance/refactor-tasks/P6-18-flowchart-elk-layout.md 引入 elkjs 做流程图自动布局（动态加载，失败退回手写布局）。只跑 §6。提交 "P6-18: elkjs layered layout for workflow flowchart (lazy)".
```
