import { describe, expect, it } from 'vitest'

import type { AgentToolCall } from '@/types/agent'

import {
  getToolPresentation,
  isSensitiveDisplayText,
  safeBusinessText,
  sanitizeToolMetadata,
} from './toolPresentation'

function toolCall(overrides: Partial<AgentToolCall> = {}): AgentToolCall {
  return {
    id: 'call-1',
    conversation_id: 'conversation-1',
    turn_id: 'turn-1',
    call_seq: 1,
    skill_id: 'task-workflow',
    skill_version: '1',
    tool_name: 'task_manage.create',
    tool_version: '1',
    arguments: {},
    input_fingerprint: 'fingerprint',
    status: 'completed',
    result_summary: {},
    task_id: null,
    evidence_ids: [],
    latency_ms: 12,
    approval_id: null,
    error_code: null,
    idempotency_key: 'call-key',
    created_at: '2026-07-13T00:00:00Z',
    updated_at: '2026-07-13T00:00:01Z',
    completed_at: '2026-07-13T00:00:01Z',
    ...overrides,
  }
}

describe('toolPresentation', () => {
  it.each([
    ['task_manage.create_task', '创建研究任务'],
    ['plan_manage.approve_plan', '批准调研计划'],
    ['execution_manage.start_execution', '推进调研执行'],
    ['research_read.list_evidence', '读取研究证据'],
    ['report_manage.confirm_report', '确认研究报告'],
  ])('maps %s to a Chinese business label', (toolName, expected) => {
    expect(getToolPresentation(toolCall({ tool_name: toolName })).label).toBe(
      expected,
    )
  })

  it('filters case-insensitive and nested sensitive keys from metadata', () => {
    const sanitized = sanitizeToolMetadata({
      action: 'create',
      monkey: 'kept',
      tokenizerMode: 'kept-too',
      API_KEY: 'secret-value',
      nested: {
        accessToken: 'token-value',
        source_path: '/private/path',
        BASE_URL: 'https://private.example',
        safe_count: 2,
      },
      rows: [{ Secret: 'hidden' }, { status: 'ready' }],
    })

    expect(sanitized).toEqual({
      action: 'create',
      monkey: 'kept',
      tokenizerMode: 'kept-too',
      nested: { safe_count: 2 },
      rows: [{}, { status: 'ready' }],
    })
    expect(JSON.stringify(sanitized)).not.toContain('secret-value')
    expect(JSON.stringify(sanitized)).not.toContain('/private/path')
  })

  it.each([
    'C:\\Users\\Admin\\private.txt',
    'path=C:\\Users\\Admin\\private.txt',
    '[C:\\Users\\Admin\\private.txt]',
    '\\\\server\\share\\private.txt',
    'path=\\\\server\\share\\private.txt',
    '/etc/passwd',
    '/root/private.txt',
    '/opt/service/config',
    '/home/user/.env',
    '/Users/admin/private',
    '/var/log/private',
    '/tmp/private',
    '/mnt/data/private.txt',
    '/mnt/data',
    '/x',
    '/workspace/project/.env',
    '/data/x',
    'Authorization: Bearer abc.def.ghi',
    'Authorization=private-value',
    'auth: private-value',
    'password=hunter2',
    'credential: private-value',
    'api_key=private-value',
    'token: private-value',
    'secret = private-value',
    'sk-proj-abcdefgh12345678',
    'sk-abcdefgh12345678',
    'ghp_1234567890abcdefghijklmnopqrstuvwxyz',
    'github_pat_11AA0abcdefghijklmnopqrstuv',
    ['xoxb', '1234567890', 'abcdefghijklmnop'].join('-'),
    ['xoxa', '1234567890', 'abcdefghijklmnop'].join('-'),
    'AKIAIOSFODNN7EXAMPLE',
    'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c',
    'https://user@example.org/private/report',
    'https://user%3Apass@example.org/private/report',
    'Traceback (most recent call last): File private.py',
  ])('detects unsafe display text: %s', (value) => {
    expect(isSensitiveDisplayText(value)).toBe(true)
    expect(safeBusinessText(value, '安全替代文案')).toBe('安全替代文案')
  })

  it.each([
    'tokenizer stack analysis',
    'stack-based retrieval method',
    'API key configuration is missing',
    'API key: missing',
    'token: unavailable',
    'credential: not configured',
    'password: redacted',
    'secret: none',
    'auth: null',
    'secret: absent',
    'Authorization: Bearer missing',
    'Authorization: Bearer missing.',
    'Bearer unavailable.',
    '请在设置页配置凭据后重试',
    'https://example.com/workspace/project',
    'relative/path/to/document.md',
    '/',
    'precision / recall',
    'A / B',
  ])('preserves ordinary non-secret copy: %s', (value) => {
    expect(isSensitiveDisplayText(value)).toBe(false)
    expect(safeBusinessText(value, 'fallback')).toBe(value)
  })

  it('uses stable fallback copy for unknown tools without exposing arguments', () => {
    const presentation = getToolPresentation(
      toolCall({
        tool_name: 'future_group.do_private_thing',
        arguments: { token: 'do-not-render', prompt: 'private prompt' },
      }),
    )

    expect(presentation.label).toBe('处理研究请求')
    expect(presentation.summary).toBe('这项受控研究能力已完成。')
    expect(JSON.stringify(presentation)).not.toContain('do-not-render')
    expect(JSON.stringify(presentation)).not.toContain('private prompt')
    expect(JSON.stringify(presentation)).not.toContain(
      'future_group.do_private_thing',
    )
  })

  it('allowlists collapsed technical metadata and never includes arguments', () => {
    const presentation = getToolPresentation(
      toolCall({
        arguments: { task_id: 'task-secret', safe: 'still-private-input' },
        result_summary: {
          ok: true,
          next_action: '审阅计划',
          arbitrary_payload: 'do-not-show',
        },
      }),
    )

    expect(presentation.technicalMetadata).toEqual({
      call_seq: 1,
      skill_version: '1',
      tool_version: '1',
      latency_ms: 12,
    })
    expect(presentation.nextAction).toBe('审阅计划')
    expect(JSON.stringify(presentation)).not.toContain('still-private-input')
    expect(JSON.stringify(presentation)).not.toContain('do-not-show')
  })

  it('rejects sensitive paths and credential hints even inside nominal summaries', () => {
    const presentation = getToolPresentation(
      toolCall({
        result_summary: {
          summary: 'Read C:\\Users\\Admin\\secret.txt with API token abc',
          next_action: 'Open base_url=https://private.example',
        },
      }),
    )

    expect(presentation.summary).toBe('这项受控研究能力已完成。')
    expect(presentation.nextAction).toBeNull()
    expect(JSON.stringify(presentation)).not.toContain('Users')
    expect(JSON.stringify(presentation)).not.toContain('private.example')
  })
})
