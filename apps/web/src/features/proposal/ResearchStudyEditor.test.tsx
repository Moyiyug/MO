import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import type { ResearchExperimentsView, StudySpec } from '@/types/researchWorkspace'
import { ResearchStudyEditor } from './ResearchStudyEditor'
import { ResearchStudyLearning } from './ResearchStudyLearning'

it('fills missing beginner settings while keeping the user choice and advanced inputs collapsed', () => {
  const onSave = vi.fn()
  const spec: StudySpec = { domain: 'bandit', title: '窗口实验', question: '窗口会更好吗？', purpose: 'exploration', settings: { seed: 7 } }
  const examples = [{ id: 'bandit', spec: { ...spec, baseline: 'cumulative_epsilon', method: 'fixed_window', settings: { seed: 42, rounds: 480 }, rationale: '小规模合成示例' },
    review: { settings_labels: { seed: '随机种子', rounds: '轮次' }, choices: [] } }] as unknown as ResearchExperimentsView['examples']
  render(<ResearchStudyEditor initial={spec} examples={examples} isNew saving={false} onSave={onSave} onCancel={vi.fn()} />)
  expect(screen.getByLabelText('随机种子')).not.toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '补齐入门建议' }))
  fireEvent.click(screen.getByRole('button', { name: '保存提案' }))
  expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ settings: { seed: 7, rounds: 480 }, baseline: 'cumulative_epsilon', method: 'fixed_window' }))
})

it('offers optional prediction as discussion without pretending an experiment ran', () => {
  const onAsk = vi.fn()
  const version = { revision: 1, spec: { title: '窗口实验', question: '窗口会更好吗？', baseline: 'a', method: 'b' },
    review: { methods: {}, conditions: { environment: '合成环境', limitation: '不能代替真实数据' } } }
  render(<ResearchStudyLearning version={version as never} onAsk={onAsk} />)
  fireEvent.click(screen.getByText('先看懂这次比较'))
  fireEvent.change(screen.getByRole('textbox'), { target: { value: '我觉得短窗口适应更快' } })
  fireEvent.click(screen.getByRole('button', { name: '带着预测讨论' }))
  expect(onAsk).toHaveBeenCalledWith(expect.stringMatching(/^本轮先讨论方案，不修改提案。/))
  expect(onAsk).toHaveBeenCalledWith(expect.stringContaining('不要把预测当成实测'))
})
