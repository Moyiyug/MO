import { useState } from 'react'

import { useRootRepair } from '@/api/repro'

/** Offer the dsh-style permission repair for a configured root the sandbox could not label. Two explicit steps: show the plan, then confirm. */
export function RootRepair({ path }: { path: string }) {
  const m = useRootRepair()
  const [plan, setPlan] = useState<string[] | null>(null)
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null)
  if (result) return <p className={result.ok ? 'repro-muted' : 'repro-err'} data-testid="repro-root-repair-result" role="status">{result.message}</p>
  if (!plan) return (
    <button type="button" className="m3-btn m3-btn--text" data-testid="repro-root-repair" disabled={m.isPending}
      onClick={() => m.mutate({ path, dry_run: true }, { onSuccess: (r) => setPlan(r.plan ?? []) })}>修复原目录权限…</button>
  )
  return (
    <div className="repro-root-repair" data-testid="repro-root-repair-confirm">
      <p>将以当前用户身份执行以下操作（先备份，失败自动回滚），只修改 <code>{path}</code> 本身：</p>
      <ol>{plan.map((p) => <li key={p}><code>{p}</code></li>)}</ol>
      <div className="m3-create-actions">
        <button type="button" className="m3-btn m3-btn--text" onClick={() => setPlan(null)} disabled={m.isPending}>取消</button>
        <button type="button" className="m3-btn m3-btn--filled" data-testid="repro-root-repair-go" disabled={m.isPending}
          onClick={() => m.mutate({ path, confirm: true }, {
            onSuccess: (r) => setResult({ ok: r.ok, message: r.message }),
            onError: (e) => setResult({ ok: false, message: String(e) }),
          })}>{m.isPending ? '正在修复…' : '确认修复'}</button>
      </div>
      {m.error ? <p className="repro-err">{String(m.error)}</p> : null}
    </div>
  )
}
