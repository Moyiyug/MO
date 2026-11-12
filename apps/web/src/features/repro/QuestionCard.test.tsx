import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { ReproQuestion } from '@/api/repro'

import { QuestionForm } from './QuestionCard'

const qs: ReproQuestion[] = [
  { id: 'q_gpu', kind: 'choice', topic: 'gpu', question: '没有 GPU，怎么办？', options: [{ value: 'cpu', label: '缩小到 CPU' }, { value: 'stop', label: '只诊断' }], round: 1, answer: null },
  { id: 'q_tok', kind: 'secret', topic: 'credential', question: 'HF token', options: [], round: 1, answer: null },
]

describe('QuestionForm', () => {
  it('requires an explicit selection for a command-bound scale card', () => {
    const onSubmit = vi.fn()
    render(<QuestionForm onSubmit={onSubmit} questions={[{
      id: 'scale-1', kind: 'scale', topic: 'scale_down', question: '确认规模', command: 'python experiment.py',
      options: [{ value: 'run', label: '运行一次' }, { value: 'stop', label: '停止' }], round: 1, answer: null,
    }]} />)
    const submit = screen.getByTestId('repro-answer-submit')
    expect(submit).toBeDisabled()
    fireEvent.click(screen.getByLabelText('运行一次'))
    fireEvent.click(submit)
    expect(onSubmit).toHaveBeenCalledWith({ 'scale-1': 'run' })
  })
  it('requires blocking answers and submits values', () => {
    const onSubmit = vi.fn()
    render(<QuestionForm questions={qs} onSubmit={onSubmit} />)
    const btn = screen.getByTestId('repro-answer-submit')
    expect(btn).toBeDisabled()
    const secret = screen.getByLabelText('HF token')
    expect(secret).toHaveAttribute('type', 'password')
    fireEvent.change(secret, { target: { value: 'hf_x' } })
    fireEvent.click(screen.getByLabelText('只诊断'))
    fireEvent.click(btn)
    expect(onSubmit).toHaveBeenCalledWith({ q_gpu: 'stop', q_tok: 'hf_x' })
  })
})
