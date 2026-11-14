import { useId, useState, type FormEvent } from 'react'
import { AlertTriangle, CheckCircle2, ExternalLink, Eye, EyeOff, KeyRound, Loader2, ShieldCheck, XCircle } from 'lucide-react'

import { useApiKeys, useClearApiKey, useSaveApiKey, useTestApiKey } from '@/api/apiKeys'
import { MOError } from '@/api/client'
import { QueryState } from '@/components/common/QueryState'
import type { ApiKeyStatus, ApiKeyTestResult } from '@/types'

function sourceLabel(row: ApiKeyStatus): string {
  if (row.source === 'settings') return '在设置页保存'
  if (row.source === 'env') return '来自服务端环境变量（.env）'
  return '未配置'
}

function errorText(error: unknown, fallback: string): string {
  if (error instanceof MOError && typeof error.detail === 'string' && error.status < 500) return error.detail
  return fallback
}

function TestResultLine({ result }: { result: ApiKeyTestResult }) {
  const tone = result.ok ? 'ok' : result.status === 'quota' || result.status === 'rate_limited' || result.status === 'unsupported' ? 'warn' : 'error'
  const Icon = tone === 'ok' ? CheckCircle2 : tone === 'warn' ? AlertTriangle : XCircle
  return (
    <p className={`m3-key-result m3-key-result--${tone}`} role="status">
      <Icon aria-hidden />
      <span>{result.message}{result.ok && result.latency_ms != null ? `（${(result.latency_ms / 1000).toFixed(1)} 秒）` : ''}</span>
    </p>
  )
}

function ApiKeyRow({ row }: { row: ApiKeyStatus }) {
  const inputId = useId()
  const [value, setValue] = useState('')
  const [visible, setVisible] = useState(false)
  const [notice, setNotice] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  const [result, setResult] = useState<ApiKeyTestResult | null>(null)
  const save = useSaveApiKey()
  const clear = useClearApiKey()
  const test = useTestApiKey()
  const busy = save.isPending || clear.isPending || test.isPending

  const onSave = (event: FormEvent) => {
    event.preventDefault()
    const apiKey = value.trim()
    if (!apiKey) return
    setNotice(null)
    setResult(null)
    save.mutate(
      { provider: row.provider, apiKey },
      {
        onSuccess: () => {
          setValue('')
          setVisible(false)
          setNotice({ tone: 'ok', text: row.testable ? '已保存，立即生效。可以点「测试连接」确认一下。' : '已保存，立即生效。' })
        },
        onError: (error) => setNotice({ tone: 'error', text: errorText(error, '保存失败，请稍后重试。') }),
      },
    )
  }

  const onClear = () => {
    const consequence = row.env_fallback ? '清除后会改用服务端 .env 里的 Key。' : '清除后这项服务将不可用。'
    if (!window.confirm(`确定清除在设置页保存的 ${row.label} Key 吗？${consequence}`)) return
    setNotice(null)
    setResult(null)
    clear.mutate(row.provider, {
      onSuccess: () => setNotice({ tone: 'ok', text: row.env_fallback ? '已清除，现在使用 .env 里的 Key。' : '已清除。' }),
      onError: (error) => setNotice({ tone: 'error', text: errorText(error, '清除失败，请稍后重试。') }),
    })
  }

  const onTest = () => {
    setNotice(null)
    setResult(null)
    test.mutate(row.provider, {
      onSuccess: setResult,
      onError: () => setResult({ ok: false, status: 'network', message: '测试请求没有完成，请确认 MO 服务在运行后重试。', latency_ms: null }),
    })
  }

  return (
    <li className="m3-key-row" data-provider={row.provider}>
      <div className="m3-key-head">
        <span className="m3-settings-row-icon" aria-hidden><KeyRound /></span>
        <div className="min-w-0 flex-1">
          <div className="m3-key-title">
            <h3 className="m3-settings-row-title">{row.label}</h3>
            {row.required && <span className="m3-badge">必需</span>}
          </div>
          <p className="m3-settings-row-sub">{row.purpose}</p>
          <p className="m3-settings-row-sub m3-key-state">
            {row.configured ? (
              <>当前：<span className="m3-key-mask">{row.masked}</span> · {sourceLabel(row)}</>
            ) : (
              <>{row.required ? '尚未配置，MO 的对话和报告都需要它。' : '尚未配置，可选。'}</>
            )}
          </p>
        </div>
        <span className={`m3-badge ${row.configured ? 'm3-badge--primary' : 'm3-badge--wait'}`}>
          {row.configured ? '已配置' : '未配置'}
        </span>
      </div>

      <details className="m3-settings-disclosure m3-key-manage" open={!row.configured || undefined}>
        <summary>{row.configured ? '管理密钥' : '配置密钥'}</summary>
      <form className="m3-key-form" onSubmit={onSave}>
        <div className="m3-field m3-key-field">
          <label htmlFor={inputId}>{row.configured ? '替换为新的 API Key' : 'API Key'}</label>
          <input
            id={inputId}
            type={visible ? 'text' : 'password'}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            placeholder={row.configured ? '粘贴新的 Key 以替换' : '粘贴 Key，例如 sk-…'}
            autoComplete="off"
            spellCheck={false}
            autoCapitalize="off"
            data-lpignore="true"
            disabled={busy}
          />
          <button
            type="button"
            className="m3-btn m3-btn--icon m3-key-eye"
            aria-label={visible ? '隐藏 Key' : '显示 Key'}
            aria-pressed={visible}
            onClick={() => setVisible((v) => !v)}
            disabled={!value}
          >
            {visible ? <EyeOff /> : <Eye />}
          </button>
        </div>
        <div className="m3-key-actions">
          <button type="submit" className="m3-btn m3-btn--filled" disabled={busy || !value.trim()}>
            {save.isPending ? <Loader2 className="animate-spin" aria-hidden /> : null}
            保存
          </button>
          {row.testable && (
            <button type="button" className="m3-btn m3-btn--outlined" onClick={onTest} disabled={busy || !row.configured}>
              {test.isPending ? <Loader2 className="animate-spin" aria-hidden /> : null}
              {test.isPending ? '正在测试…' : '测试连接'}
            </button>
          )}
          {row.source === 'settings' && (
            <button type="button" className="m3-btn m3-btn--text" onClick={onClear} disabled={busy}>
              清除
            </button>
          )}
          <a className="m3-btn m3-btn--text m3-key-console" href={row.console_url} target="_blank" rel="noreferrer noopener">
            获取 Key <ExternalLink aria-hidden />
          </a>
        </div>
      </form>
      </details>
      {notice && (
        <p className={`m3-key-result m3-key-result--${notice.tone}`} role={notice.tone === 'error' ? 'alert' : 'status'}>
          {notice.tone === 'ok' ? <CheckCircle2 aria-hidden /> : <XCircle aria-hidden />}
          <span>{notice.text}</span>
        </p>
      )}
      {result && <TestResultLine result={result} />}
    </li>
  )
}

export function ApiKeySettings() {
  const query = useApiKeys()
  return (
    <section id="settings-keys" className="m3-settings-section" aria-labelledby="settings-keys-title">
      <h2 id="settings-keys-title" className="m3-settings-h2">API 密钥</h2>
      <p className="m3-settings-lead">填写模型和搜索服务的 Key。保存后立即生效，不用重启。</p>
      <details className="m3-settings-disclosure m3-settings-help"><summary><ShieldCheck aria-hidden />密钥如何保存</summary><p>密钥加密保存在 MO 服务端，页面只显示末 4 位。此处保存的值优先于服务端环境配置；清除后会恢复环境配置。</p></details>
      <QueryState
        isLoading={query.isLoading}
        isError={query.isError}
        error={query.error}
        onRetry={() => void query.refetch()}
        isEmpty={!query.data?.providers.length}
        emptyTitle="暂时读不到密钥状态"
        emptyDescription="请确认 MO 服务在运行。"
      >
        <ul className="m3-card m3-settings-card m3-key-list">
          {query.data?.providers.map((row) => <ApiKeyRow key={row.provider} row={row} />)}
        </ul>
      </QueryState>
    </section>
  )
}
