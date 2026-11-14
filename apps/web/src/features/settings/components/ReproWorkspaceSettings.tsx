import { useMutationState } from '@tanstack/react-query'
import { useState } from 'react'

import { MOError } from '@/api/client'
import { type ReproWorkspaceRoot, useReproRuns, useWorkspaceAutoRepair } from '@/api/repro'
import { ActionFeedback } from '@/components/common/ActionFeedback'

function WorkspaceAutoRepair({ path, workspace, query }: {
  path: string; workspace: ReproWorkspaceRoot; query: ReturnType<typeof useReproRuns>
}) {
  const save = useWorkspaceAutoRepair(path)
  const attempts = useMutationState({ filters: { mutationKey: ['repro', 'workspace-auto-repair', path], exact: true },
    select: ({ mutationId, state }) => ({ id: mutationId, status: state.status, error: state.error }),
  })
  const last = attempts.at(-1)
  const [confirming, setConfirming] = useState(false)
  const [verified, setVerified] = useState<number>()
  const uncertain = last?.status === 'error' && (!(last.error instanceof MOError)
    || last.error.status === 0 || last.error.status === 408 || last.error.status >= 500) && last.id !== verified
  const pending = last?.status === 'pending'
  const enabled = workspace.auto_repair === true
  const supported = typeof workspace.auto_repair === 'boolean'
  const locked = pending || uncertain || query.isError || query.isFetching

  async function recheck() {
    const result = await query.refetch()
    if (!result.isError && result.data?.workspace_root?.configured === path
      && typeof result.data.workspace_root.auto_repair === 'boolean') setVerified(last?.id)
  }

  function submit(next: boolean) {
    if (locked || !supported) return
    setConfirming(false)
    save.mutate(next)
  }

  return <>
    <div className="m3-settings-row m3-settings-row--stack">
      <div className="min-w-0 flex-1">
        <p className="m3-settings-row-title">启动时修复目录权限</p>
        <p className="m3-settings-row-sub break-all">配置目录 <code>{path}</code></p>
        {workspace.fallback ? <p className="m3-settings-row-sub">当前使用备用工作区，隔离执行继续生效。</p> : null}
        {workspace.note && !workspace.fallback ? <p className="m3-settings-row-sub">工作区权限待检查。权限不足时，命令会被阻止。</p> : null}
      </div>
      {supported ? <button type="button" className="m3-btn m3-btn--outlined" disabled={locked || confirming}
        onClick={() => enabled ? submit(false) : setConfirming(true)}>
        {enabled ? '关闭启动时权限修复' : '开启启动时权限修复'}
      </button> : <p className="m3-settings-row-sub">服务未提供启动时权限修复设置。</p>}
    </div>
    {confirming ? <ActionFeedback state="waiting" title="确认修复范围"
      description="从下次启动 MO 服务起，若上面配置目录的权限不足，MO 可尝试修复。若仍无法安全使用，会选用可用的备用工作区。"
      action={<div className="flex flex-wrap gap-2">
        <button type="button" className="m3-btn m3-btn--text" onClick={() => setConfirming(false)}>取消</button>
        <button type="button" className="m3-btn m3-btn--tonal" disabled={locked} onClick={() => submit(true)}>确认开启</button>
      </div>} /> : null}
    {pending ? <ActionFeedback state="pending" description="正在保存工作区设置。" /> : null}
    {uncertain ? <ActionFeedback state="unknown" description="暂时无法确认是否保存，请先读取当前设置。"
      action={<button type="button" className="m3-btn m3-btn--text" disabled={query.isFetching}
        onClick={() => void recheck()}>重新读取工作区设置</button>} /> : null}
    {last?.status === 'error' && !uncertain && last.id !== verified
      ? <ActionFeedback state="submit-error" description="无法保存此工作区的权限设置。请检查服务配置。" /> : null}
  </>
}

export function ReproWorkspaceSettings() {
  const query = useReproRuns()
  const workspace = query.data?.workspace_root
  return <section className="m3-card m3-settings-card mt-4" aria-labelledby="repro-workspace-settings-title">
    <div className="m3-settings-row"><h3 id="repro-workspace-settings-title" className="m3-settings-row-title">复现工作区</h3></div>
    {query.isLoading ? <ActionFeedback state="loading" description="正在读取工作区设置。" /> : null}
    {query.isError ? <ActionFeedback state={workspace ? 'stale' : 'read-error'} description="无法读取工作区设置。"
      action={query.isFetching ? undefined : <button type="button" className="m3-btn m3-btn--text"
        onClick={() => void query.refetch()}>重试读取</button>} /> : null}
    {workspace?.configured ? <WorkspaceAutoRepair key={workspace.configured} path={workspace.configured} workspace={workspace} query={query} /> : null}
    {query.isSuccess && !workspace?.configured ? <div className="m3-settings-row"><p className="m3-settings-row-sub">设置专用工作区目录后，可为该目录开启启动时权限修复。</p></div> : null}
  </section>
}
