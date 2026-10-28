import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { ReproQuestion } from '@/api/repro'

import { QuestionForm } from './QuestionCard'

const qs: ReproQuestion[] = [
  { id: 'q_gpu', kind: 'choice', topic: 'gpu', question: '没有 GPU，怎么办？', options: [{ value: 'cpu', label: '缩小到 CPU' }, { value: 'stop', label: '只诊断' }], round: 1, answer: null },
  { id: 'q_tok', kind: 'secret', topic: 'credential', question: 'HF token', options: [], round: 1, answer: null },
]

describe('QuestionForm', () => {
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
