import { useMutationState } from '@tanstack/react-query'
import { useState } from 'react'

import { MOError } from '@/api/client'
import { type RootRepairResult, useRootRepair, useReproRuns } from '@/api/repro'
import { ActionFeedback } from '@/components/common/ActionFeedback'

function repairFailure(result?: RootRepairResult) {
  if (result?.rolled_back) return '修复失败，已回滚目录权限。请联系服务管理员核对工作区配置。'
  if (result?.backup) return '修复失败，目录权限可能仍有改动。请联系服务管理员检查权限，并使用服务端保存的备份手动恢复。'
  return '修复失败，未修改目录权限。请检查工作区配置。'
}

export function RootRepair({ path }: { path: string }) {
  const repair = useRootRepair(path)
  const root = useReproRuns()
  // Mutation cache owns the response and pending identity even while this view is unmounted.
  const attempts = useMutationState({ filters: { mutationKey: ['repro', 'root-repair', path], exact: true },
    select: (mutation) => ({ status: mutation.state.status, error: mutation.state.error,
      input: mutation.state.variables as { confirm?: boolean; dry_run?: boolean } | undefined,
      data: mutation.state.data as (RootRepairResult & { plan?: string[] }) | undefined,
      id: mutation.mutationId }),
  })
  const latest = attempts.at(-1)
  const [cancelled, setCancelled] = useState<number>()
  const [check, setCheck] = useState<string>()
  const pending = latest?.status === 'pending'
  const confirmed = latest?.input?.confirm
  const result = latest?.data
  const unknown = latest?.status === 'error' && (!(latest.error instanceof MOError)
    || latest.error.status === 0 || latest.error.status === 408 || latest.error.status >= 500)
  const plan = latest?.status === 'success' && latest.id !== cancelled && result?.plan?.length ? result.plan : undefined

  async function recheck() {
    setCheck(undefined)
    const response = await root.refetch()
    setCheck(response.isError ? '工作区配置读取失败，仍不能确认上次修复结果。'
      : response.data?.workspace_root?.configured === path && !response.data.workspace_root.fallback
        ? '当前配置已使用原目录。此状态不替代上次权限修改的结果记录。'
        : '当前仍使用备用目录，无法确认上次修复结果；请联系服务管理员核对。')
  }
  const recheckAction = <button type="button" className="m3-btn m3-btn--text" disabled={root.isFetching}
    onClick={() => void recheck()}>重新读取工作区配置</button>

  if (confirmed) return <div data-testid={pending ? undefined : 'repro-root-repair-result'}>
    <ActionFeedback state={pending ? 'pending' : unknown ? 'unknown' : result?.ok ? 'success' : 'submit-error'}
      title={result?.ok ? '已修复' : undefined}
      description={pending ? '正在修复原目录权限。' : unknown ? '暂时无法确认是否修复。请重新读取工作区配置；核对前不会再次发起修复。'
        : result?.ok ? '原目录权限已通过验证。' : repairFailure(result)} action={recheckAction} />
    {check ? <p role="status">{check}</p> : null}
  </div>

  if (!plan) return <>
    <button type="button" className="m3-btn m3-btn--text" data-testid="repro-root-repair" disabled={pending}
      onClick={() => repair.mutate({ path, dry_run: true })}>
      {pending ? '正在读取修复方案…' : '修复原目录权限…'}
    </button>
    {latest?.status === 'error' ? <ActionFeedback state="read-error" description="暂时无法取得修复方案，请重新读取。" /> : null}
    {latest?.status === 'success' && latest.id !== cancelled ? <ActionFeedback state="read-error" description="未取得可审阅的修复方案，请重新读取。" /> : null}
  </>

  return <div className="repro-root-repair" data-testid="repro-root-repair-confirm">
    <p>将以当前用户身份执行以下操作（先备份，失败时尝试回滚），只修改 <code>{path}</code> 本身：</p>
    <ol>{plan.map((step) => <li key={step}><code>{step}</code></li>)}</ol>
    <div className="repro-repair-actions">
      <button type="button" className="m3-btn m3-btn--text" onClick={() => setCancelled(latest?.id)}>取消</button>
      <button type="button" className="m3-btn m3-btn--tonal" data-testid="repro-root-repair-go"
        onClick={() => repair.mutate({ path, confirm: true })}>确认修复</button>
    </div>
  </div>
}
