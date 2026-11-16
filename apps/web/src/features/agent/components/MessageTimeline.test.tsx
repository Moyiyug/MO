import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { MOError } from '@/api/client'
import type { AgentToolCall, ConversationMessage } from '@/types/agent'

import { toolCardFromAgentToolCall } from '../presentationModels'

import { AgentErrorCard } from './AgentErrorCard'
import { MessageTimeline } from './MessageTimeline'

function message(
  id: string,
  seq: number,
  role: ConversationMessage['role'],
  content: string,
  overrides: Partial<ConversationMessage> = {},
): ConversationMessage {
  return {
    id,
    conversation_id: 'conversation-1',
    seq,
    role,
    content,
    turn_id: null,
    tool_call_id: null,
    task_id: null,
    evidence_ids: [],
    idempotency_key: null,
    input_fingerprint: null,
    created_at: '2026-07-13T00:00:00Z',
    ...overrides,
  }
}

function toolCall(): AgentToolCall {
  return {
    id: 'call-1',
    conversation_id: 'conversation-1',
    turn_id: 'turn-1',
    call_seq: 1,
    skill_id: 'research-design',
    skill_version: '1',
    tool_name: 'research_read.evidence',
    tool_version: '1',
    arguments: { token: 'never-render', prompt: 'hidden argument' },
    input_fingerprint: 'hidden-fingerprint',
    status: 'completed',
    result_summary: { ok: true, next_action: '审阅证据' },
    task_id: 'task /1',
    evidence_ids: ['evidence /1'],
    latency_ms: 8,
    approval_id: null,
    error_code: null,
    idempotency_key: 'hidden-key',
    created_at: '2026-07-13T00:00:00Z',
    updated_at: '2026-07-13T00:00:01Z',
    completed_at: '2026-07-13T00:00:01Z',
  }
}

describe('MessageTimeline', () => {
  it('keeps the reproduction link visible after the tool process folds', () => {
    render(<MemoryRouter><MessageTimeline messages={[
      message('question', 1, 'user', '准备复现'),
      message('tool', 2, 'tool', '{}', { turn_id: 'turn-repro', tool_call_id: 'call-repro', tool_presentation: {
        tool_call_id: 'call-repro', skill_id: 'research-discussion', skill_version: '1',
        tool_name: 'repro.prepare', tool_version: '1', status: 'completed', task_id: null,
        evidence_ids: [], latency_ms: 1, error_code: null, summary: '等待审阅计划', next_action: null,
        repro_run_id: 'abcdef012345',
      } }),
      message('answer', 3, 'assistant', '已准备，请审阅计划。', { turn_id: 'turn-repro' }),
    ]} /></MemoryRouter>)
    expect(screen.getByRole('link', { name: '打开复现工作台' })).toHaveAttribute('href', '/repro/abcdef012345')
  })
  it('uses a centered research thread with compact user and editorial assistant messages', () => {
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message('user', 1, 'user', 'Compact question'),
            message('assistant', 2, 'assistant', 'Editorial answer'),
          ]}
        />
      </MemoryRouter>,
    )

    expect(screen.getByRole('list', { name: 'Agent 消息记录' })).toHaveClass(
      'mo-agent-thread',
    )
    expect(screen.getByText('Compact question').closest('div')).toHaveClass(
      'mo-agent-message-user',
    )
    expect(screen.getByText('Editorial answer').closest('.mo-agent-message-assistant')).toBeInTheDocument()
  })

  it('sorts persisted messages by numeric seq and inserts a draft after its turn', () => {
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message('later', 10, 'user', 'Later turn'),
            message('turn-user', 2, 'user', 'Question', { turn_id: 'turn-1' }),
            message('earlier', 1, 'assistant', 'Earlier'),
          ]}
          draftByTurn={{ 'turn-1': 'Streaming answer' }}
        />
      </MemoryRouter>,
    )

    const items = screen.getAllByRole('listitem').map((item) => item.textContent)
    expect(items).toEqual([
      expect.stringContaining('Earlier'),
      expect.stringContaining('Question'),
      expect.stringContaining('Streaming answer'),
      expect.stringContaining('Later turn'),
    ])
  })

  it('prefers a persisted assistant message and deduplicates its stream draft', () => {
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message('user', 1, 'user', 'Question', { turn_id: 'turn-1' }),
            message('assistant', 2, 'assistant', 'Persisted answer', {
              turn_id: 'turn-1',
            }),
          ]}
          draftByTurn={{ 'turn-1': 'Duplicate draft' }}
        />
      </MemoryRouter>,
    )

    expect(screen.getByText('Persisted answer')).toBeInTheDocument()
    expect(screen.queryByText('Duplicate draft')).not.toBeInTheDocument()
  })

  it('uses safe Markdown for assistants and never renders raw HTML', () => {
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message(
              'assistant',
              1,
              'assistant',
              '**safe** <script>window.bad = true</script><img src=x onerror=alert(1)>',
            ),
          ]}
        />
      </MemoryRouter>,
    )

    expect(screen.getByText('safe').tagName).toBe('STRONG')
    expect(document.querySelector('script')).not.toBeInTheDocument()
    expect(document.querySelector('img')).not.toBeInTheDocument()
  })

  it('replaces assistant content containing an absolute local path', () => {
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message(
              'assistant',
              1,
              'assistant',
              'Read C:\\Users\\Admin\\private.txt for the result',
            ),
          ]}
        />
      </MemoryRouter>,
    )

    expect(
      screen.getByText('回答包含无法安全展示的技术信息。'),
    ).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('Users')
  })

  it('filters secrets from streamed assistant drafts', () => {
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message('user', 1, 'user', 'Question', { turn_id: 'turn-1' }),
          ]}
          draftByTurn={{
            'turn-1':
              'Temporary credential github_pat_11AA0abcdefghijklmnopqrstuv from /data/token.txt',
          }}
        />
      </MemoryRouter>,
    )

    expect(document.body).not.toHaveTextContent('github_pat_')
    expect(document.body).not.toHaveTextContent('/data/token.txt')
    expect(document.body).toHaveTextContent('无法安全展示')
  })

  it('filters arbitrary Unix paths from persisted assistant messages', () => {
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message(
              'assistant',
              1,
              'assistant',
              `Read /workspace/project/.env with ${['xoxa', '1234567890', 'abcdefghijklmnop'].join('-')}`,
            ),
          ]}
        />
      </MemoryRouter>,
    )

    expect(document.body).not.toHaveTextContent('/workspace/project/.env')
    expect(document.body).not.toHaveTextContent('xoxa-')
    expect(document.body).toHaveTextContent('无法安全展示')
  })

  it('renders tool and system messages as structured safe cards with canonical actions', () => {
    const call = toolCall()
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message('tool', 1, 'tool', JSON.stringify({ token: 'raw-secret' }), {
              tool_call_id: call.id,
              task_id: call.task_id,
              evidence_ids: call.evidence_ids,
            }),
            message('system', 2, 'system', 'C:\\private\\stack token=bad'),
          ]}
          toolCardsById={{ [call.id]: toolCardFromAgentToolCall(call) }}
        />
      </MemoryRouter>,
    )

    expect(screen.getByText('读取研究证据')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '打开研究任务' })).toHaveAttribute(
      'href',
      '/tasks/task%20%2F1',
    )
    expect(screen.getByRole('link', { name: '查看证据 1' })).toHaveAttribute(
      'href',
      '/tasks/task%20%2F1/evidence#evidence-evidence%20%2F1',
    )
    expect(screen.getByText('系统状态已更新。')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('raw-secret')
    expect(document.body).not.toHaveTextContent('hidden argument')
    expect(document.body).not.toHaveTextContent('private\\stack')
  })

  it('allowlists technical metadata and sanitizes every displayed value', () => {
    const call = toolCall()
    const base = toolCardFromAgentToolCall(call)
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message('tool', 1, 'tool', '{}', { tool_call_id: call.id }),
          ]}
          toolCardsById={{
            [call.id]: {
              ...base,
              technicalMetadata: {
                skill_version:
                  'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c',
                tool_version: 'tokenizer stack analysis',
                latency_ms: '/data/private-run.json',
                secret: 'must-not-render',
                arbitrary_payload: 'must-not-render-either',
              },
            },
          }}
        />
      </MemoryRouter>,
    )

    expect(document.body).toHaveTextContent('tokenizer stack analysis')
    expect(document.body).not.toHaveTextContent('eyJhbGci')
    expect(document.body).not.toHaveTextContent('/data/private-run.json')
    expect(document.body).not.toHaveTextContent('must-not-render')
    expect(document.body).not.toHaveTextContent('arbitrary_payload')
  })
})

describe('AgentErrorCard', () => {
  it('offers a real recovery command when a callback is supplied', async () => {
    const user = userEvent.setup()
    const onRecover = vi.fn()

    render(
      <AgentErrorCard
        error={{
          code: 'MODEL_CALL_FAILED',
          message: '模型暂时未能完成本轮处理。',
          resolution: '请稍后重试。',
          retryable: true,
        }}
        onRecover={onRecover}
        recoverLabel="编辑后再次发送"
      />,
    )

    await user.click(screen.getByRole('button', { name: '编辑后再次发送' }))
    expect(onRecover).toHaveBeenCalledOnce()
    expect(screen.getByRole('alert')).toHaveClass('mo-agent-turn-error')
  })

  it('shows only safe actionable MOError fields', () => {
    const error = new MOError(
      500,
      'AGENT_FAILED',
      { stack: 'C:\\private\\trace', token: 'secret' },
      { resolution: '重新连接后重试', retryable: true, next_action: '重试' },
    )

    render(<AgentErrorCard error={error} />)

    expect(screen.getByText('AGENT_FAILED')).toBeInTheDocument()
    expect(screen.getByText('请求未能完成。')).toBeInTheDocument()
    expect(screen.getByText('建议：重新连接后重试')).toBeInTheDocument()
    expect(screen.getByText('可以重试')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('private\\trace')
    expect(document.body).not.toHaveTextContent('secret')
  })

  it('also redacts suspicious text from typed tool errors', () => {
    render(
      <AgentErrorCard
        error={{
          code: 'TOOL_FAILED',
          message: 'AWS key AKIAIOSFODNN7EXAMPLE',
          resolution: 'Read path=C:\\Users\\Admin\\trace.txt',
          retryable: false,
        }}
      />,
    )

    expect(screen.getByText('TOOL_FAILED')).toBeInTheDocument()
    expect(screen.getByText('请求未能完成。')).toBeInTheDocument()
    expect(screen.getByText('建议：请刷新会话状态后重试。')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('AKIAIOSFODNN7EXAMPLE')
    expect(document.body).not.toHaveTextContent('Users')
  })
})

describe('MessageTimeline discover entry (Q13 B)', () => {
  it('offers 打开发现来源 only under the latest answer and passes the question', async () => {
    const onDiscover = vi.fn()
    render(
      <MemoryRouter>
        <MessageTimeline
          messages={[
            message('u1', 1, 'user', '旧问题'),
            message('a1', 2, 'assistant', '旧回答'),
            message('u2', 3, 'user', '图索引和量化怎么选？'),
            message('a2', 4, 'assistant', '新回答'),
          ]}
          onDiscover={onDiscover}
        />
      </MemoryRouter>,
    )
    const buttons = screen.getAllByRole('button', { name: '打开发现来源' })
    expect(buttons).toHaveLength(1)
    await userEvent.click(buttons[0])
    expect(onDiscover).toHaveBeenCalledWith('图索引和量化怎么选？')
  })
})
