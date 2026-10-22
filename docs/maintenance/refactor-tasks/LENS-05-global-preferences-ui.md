# LENS-05 公共选择器与全局默认设置

> 前置：LENS-01。依据：[设计 §6](../2026-10-21-notebook-lens-design.md#6-交互规格)。PRD P-008/P-010。规模 M，5a/5b。路径相对 `apps/web/`。

## 1. 目标

让用户在设置页保存“之后新建笔记本”的默认视角；提供可复用、无障碍的三档选择器，避免全局和笔记本含义不一致。

## 2. 背景

LearningPreferences 当前全部禁用，后端尚未被前端消费。本次只启用 lens；不能把未实现的水平/长度/导师模式顺带开放。TanStack Query 是服务端真相。

## 3. 涉及文件

| 文件 | 职责 |
|---|---|
| `src/types/notebook.ts`；新 `src/types/learningPreferences.ts` | 公共 Lens/快照、偏好请求响应 |
| 新 `src/api/learningPreferences.ts` | GET/PATCH、query key、typed 错误 |
| 新 `src/features/notebook/lens.ts`、`LensSelector.tsx` | 中文名称/简述、三项单选控件 |
| `src/features/settings/components/LearningPreferences.tsx` | 全局默认读取/保存/错误/冲突 |
| `src/features/settings/SettingsView.tsx` | 仅必要接线 |
| 现有 `src/components/ui/segmented.tsx`、`src/styles/m3.css` | 仅必要无障碍/布局补充，优先原生 radio |
| 新 `LensSelector.test.tsx`、`features/settings/components/LearningPreferences.test.tsx`；相关 settings contract | 行为测试 |

## 4. 步骤与提交

- [ ] 5a 冻结前后端 enum/快照/revision 字段一致；API hook 把服务器响应写回唯一 query cache，组件仅存未提交草稿。
- [ ] 公共选择器用工程思路/均衡/实现细节和设计规定简述。无优劣排名；支持禁用、说明、error、受控值、键盘与焦点返回。
- [ ] 5b GET 成功后才显示可修改值；loading/error 提供状态和重试，不用本地 engineering 冒充服务器已保存。
- [ ] 修改即 PATCH `{lens,expected_revision}`，保存中禁重复，成功更新权威值与 revision；no-op 不发请求。失败保留原值、说明和待应用选择。
- [ ] 标题/说明明确“新建笔记本的默认偏好”“仅用于之后新建的笔记本”。去掉父卡整体 aria-disabled，其他三项继续禁用并明确未开放。
- [ ] 冲突/超时采用设计 §3.2/§6 统一对账语义；全局修改不遍历/失效所有笔记本设置，不调用创建接口。
- [ ] 用同一共享文案给 06，完成三端截图自查。相关测试/类型/改动文件 lint、审阅和本地提交 `LENS-05: shared lens selector` / `LENS-05: global creation default UI`。

## 5. 不要碰

不扩成用户画像或 preferences store；不通过 localStorage 作为偏好真相；不创建第二套 fetch；不换设计系统、不新增依赖/字体/旧令牌。

## 6. 测试

在 `apps/web`：

```powershell
npm.cmd exec -- vitest run src/features/notebook/LensSelector.test.tsx src/features/settings/components/LearningPreferences.test.tsx
npm.cmd exec -- tsc -p tsconfig.app.json --noEmit
```

对修改的 TS/TSX 文件执行现有 eslint。覆盖三值、GET 失败不写、no-op、保存/409/超时、其他偏好未开放、键盘、可访问名称、窄屏不溢出。通过 fake API 验证全局保存不修改已有笔记本；真实创建原子性由后端 02 覆盖。

## 7. 验收

- [ ] 三档含义与后端完全一致；服务端默认和保存刷新正确。
- [ ] 屏幕阅读器能区分选中/保存/失败；父卡不错误禁用已开放控件。
- [ ] 其他偏好与现有本地 key 设置无回归。

## 8. 回滚

回退页面接线，保留服务端已保存偏好；不要清用户本地草稿/设置，不动既有组件的无关样式。

## 9. Grok Build 提示词

```text
实施 LENS-05，使用现有 frontend-design/vercel-react-best-practices 技能，但 MO 的 M3 令牌与页面约束优先。仅启用全局 lens，构建共享 LensSelector，覆盖加载/保存/冲突/键盘。运行 §6、审阅和本地提交，继续 INDEX。
```
