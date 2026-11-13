import { useState } from 'react'

import { MOError } from '@/api/client'
import { useRootRepair } from '@/api/repro'
import { ActionFeedback } from '@/components/common/ActionFeedback'

export function RootRepair({ path }: { path: string }) {
  const repair = useRootRepair()
  const [plan, setPlan] = useState<string[] | null>(null)
  const [result, setResult] = useState<'success' | 'failure' | 'unknown'>()

  if (result) return (
    <div data-testid="repro-root-repair-result">
      <ActionFeedback state={result === 'success' ? 'success' : result === 'unknown' ? 'unknown' : 'submit-error'}
        title={result === 'success' ? '已修复' : undefined}
        description={result === 'unknown' ? '暂时无法确认是否修复。请重新读取工作区配置。'
          : result === 'failure' ? '工作区权限修复失败。请重新检查工作区配置。' : undefined} />
    </div>
  )

  if (!plan) return (
    <>
      <button type="button" className="m3-btn m3-btn--text" data-testid="repro-root-repair" disabled={repair.isPending}
        onClick={() => repair.mutate({ path, dry_run: true }, { onSuccess: (response) => setPlan(response.plan ?? null) })}>
        {repair.isPending ? '正在读取修复方案…' : '修复原目录权限…'}
      </button>
      {repair.error ? <ActionFeedback state="read-error" description="暂时无法取得修复方案，请重新读取。" /> : null}
    </>
  )

  return (
    <div className="repro-root-repair" data-testid="repro-root-repair-confirm">
      <p>将以当前用户身份执行以下操作（先备份，失败自动回滚），只修改 <code>{path}</code> 本身：</p>
      <ol>{plan.map((step) => <li key={step}><code>{step}</code></li>)}</ol>
      <div className="repro-repair-actions">
        <button type="button" className="m3-btn m3-btn--text" onClick={() => setPlan(null)} disabled={repair.isPending}>取消</button>
        <button type="button" className="m3-btn m3-btn--tonal" data-testid="repro-root-repair-go" disabled={repair.isPending || !plan.length}
          onClick={() => repair.mutate({ path, confirm: true }, {
            onSuccess: (response) => setResult(response.ok ? 'success' : 'failure'),
            onError: (error) => setResult(
              error instanceof MOError && error.status > 0 && error.status < 500 && error.status !== 408 ? 'failure' : 'unknown',
            ),
          })}>{repair.isPending ? '正在修复…' : '确认修复'}</button>
      </div>
    </div>
  )
}
