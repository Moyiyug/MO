export const readingCitationRefs = ['S1.1', 'S2.1', 'S3.1', 'S4.1']
export const readingCode = [50, 75, 100].map((length) => ('  ' + 'step_'.repeat(length)).slice(0, length - 2) + '  ')

export const readingDraft = [
  '## 查询流程',
  '',
  '第一句说明如何挑选入口。[S1.1] 第二句比较四份来源。[S1.1, S2.1, S3.1, S4.1] 第三句指出停止条件。[S4.1]',
  '',
  '普通段落用来说明读者可以从候选集合开始检查。',
  '',
  '- 先调用 `visit`。',
  '- 再调用 `visit`。',
  '',
  '1. 保留当前最合适的候选。',
  '',
  '2. 检查是否已经满足停止条件。',
  '',
  '### 样例代码',
  '',
  '```text',
  readingCode[0].slice(0, 25),
].join('\n')

export const readingAnswer = readingDraft + [
  readingCode[0].slice(25),
  '```',
  '',
  ...readingCode.slice(1).flatMap((line) => ['```text', line, '```', '']),
  '| 入口 | 候选集合 | 当前阈值 | 退出条件 | 调用顺序 | 来源定位 | 核对状态 | 说明 |',
  '| --- | --- | --- | --- | --- | --- | --- | --- |',
  '| 第一组 | 候选 A | 初始值 | 队列为空 | 从入口开始 | 代码片段 | 待核对 | 比较各阶段 |',
  '',
  '最后的普通段落记录读者可以自行复查的观察。',
].join('\n')
