import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Gauge, GraduationCap, Lightbulb, MessageSquare } from 'lucide-react'

import {
  fetchLearningPreferences,
  learningPreferenceKeys,
  useLearningPreferences,
  usePatchLearningPreferences,
} from '@/api/learningPreferences'
import { MOError } from '@/api/client'
import { LensSelector } from '@/features/notebook/LensSelector'
import { lensOption } from '@/features/notebook/lens'
import type { Lens } from '@/types/learningPreferences'

type Phase = 'idle' | 'saving' | 'saved' | 'conflict' | 'unknown' | 'error'

function isTimeout(error: unknown): boolean {
  return error instanceof MOError && error.errorCode === 'transport_timeout'
}

function isConflict(error: unknown): boolean {
  return error instanceof MOError && (error.status === 409 || error.errorCode === 'SETTINGS_CONFLICT')
}

function publicDetail(error: unknown, fallback: string): string {
  if (!(error instanceof MOError) || typeof error.detail !== 'string') return fallback
  const text = error.detail.trim()
  if (!text || text.length > 160 || /[\\/]/.test(text) || /https?:|api[_-]?key|sk-/i.test(text)) return fallback
  return text
}

export function LearningPreferences() {
  const queryClient = useQueryClient()
  const query = useLearningPreferences()
  const patch = usePatchLearningPreferences()
  const [draft, setDraft] = useState<Lens | null>(null)
  const [phase, setPhase] = useState<Phase>('idle')
  const [message, setMessage] = useState<string | null>(null)
  const server = query.data
  const shown = draft ?? server?.lens ?? null

  async function reload(): Promise<void> {
    await queryClient.fetchQuery({
      queryKey: learningPreferenceKeys.global(),
      queryFn: fetchLearningPreferences,
      staleTime: 0,
    })
  }

  async function reconcile(attempted: Lens, expectedRevision: number) {
    setPhase('unknown')
    setMessage('保存结果待确认')
    try {
      const latest = await queryClient.fetchQuery({
        queryKey: learningPreferenceKeys.global(),
        queryFn: fetchLearningPreferences,
        staleTime: 0,
      })
      if (latest.lens === attempted) {
        setDraft(null)
        setPhase('saved')
        setMessage('已保存。之后新建的笔记本使用这一偏好。')
        return
      }
      if (latest.revision !== expectedRevision) {
        setPhase('conflict')
        setMessage('设置已在其他页面修改，请载入最新设置后重试。')
        return
      }
      setPhase('unknown')
      setMessage('保存结果待确认')
    } catch {
      setPhase('unknown')
      setMessage('保存结果待确认。读取失败，请重新确认。')
    }
  }

  async function select(next: Lens) {
    if (!server || phase === 'saving') return
    if (phase === 'conflict') {
      setDraft(next === server.lens ? null : next)
      return
    }
    if (next === server.lens) {
      setDraft(null)
      setPhase('idle')
      setMessage(null)
      return
    }
    const expected = server.revision
    setDraft(next)
    setPhase('saving')
    setMessage('保存中')
    try {
      await patch.mutateAsync({ lens: next, expected_revision: expected })
      setDraft(null)
      setPhase('saved')
      setMessage('已保存。之后新建的笔记本使用这一偏好。')
    } catch (error) {
      if (isTimeout(error)) {
        await reconcile(next, expected)
        return
      }
      if (isConflict(error)) {
        setPhase('conflict')
        setMessage(publicDetail(error, '设置已在其他页面修改，请载入最新设置后重试。'))
        return
      }
      setPhase('error')
      setMessage(publicDetail(error, '没有保存。已保存的默认偏好未改变。'))
    }
  }

  async function loadLatest() {
    setMessage('正在载入最新设置')
    try {
      await reload()
      setDraft(null)
      setPhase('idle')
      setMessage(null)
    } catch {
      setPhase('conflict')
      setMessage('最新设置暂时读不出来。草稿还在，请再载入一次。')
    }
  }

  const statusRole = phase === 'conflict' || phase === 'error' ? 'alert' : 'status'

  return (
    <section id="settings-learning" className="m3-settings-section" aria-labelledby="settings-learning-title">
      <h2 id="settings-learning-title" className="m3-settings-h1">学习偏好</h2>
      <p className="m3-settings-lead">新建笔记本时的默认设置。已有笔记本保持自己的关注视角。</p>
      <div className="m3-notice m3-notice--info m3-settings-notice" role="note">
        <Lightbulb aria-hidden />
        <div>
          <p className="m3-settings-row-title">部分偏好尚未开放</p>
          <small>我的水平、回复长度和导师模式还不能保存在这里。导师模式可在每个笔记本的对话里单独开启。</small>
        </div>
      </div>
      <h3 className="m3-settings-h3">新建笔记本的默认值</h3>
      <div className="m3-card m3-settings-card">
        <div className="m3-settings-row m3-settings-row--top">
          <span className="m3-settings-row-icon" aria-hidden><Lightbulb /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">新建笔记本的默认偏好</p>
            <p className="m3-settings-row-sub">仅用于之后新建的笔记本，已有笔记本可单独调整</p>
          </div>
          {query.isPending && !server ? <p role="status">正在读取学习偏好</p> : null}
          {query.isError && !server ? (
            <div>
              <p role="alert">学习偏好读取失败，请重试。</p>
              <button type="button" className="m3-btn" onClick={() => void query.refetch()}>重试</button>
            </div>
          ) : null}
          {server && shown ? (
            <LensSelector
              value={shown}
              onChange={(lens) => void select(lens)}
              disabled={phase === 'saving' || phase === 'unknown'}
            />
          ) : null}
        </div>
        {server && draft && draft !== server.lens ? (
          <p className="m3-settings-row-sub">已保存的默认偏好仍是{lensOption(server.lens).label}。待应用：{lensOption(draft).label}。</p>
        ) : null}
        {message ? <p role={statusRole}>{message}</p> : null}
        {phase === 'error' && draft ? (
          <button type="button" className="m3-btn" onClick={() => void select(draft)}>重试保存</button>
        ) : null}
        {phase === 'conflict' ? (
          <button type="button" className="m3-btn" onClick={() => void loadLatest()}>载入最新设置</button>
        ) : null}
        {phase === 'unknown' ? (
          <button type="button" className="m3-btn" onClick={() => draft && server && void reconcile(draft, server.revision)}>重新确认</button>
        ) : null}
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><GraduationCap /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">我的水平</p>
            <p className="m3-settings-row-sub">决定术语解释的深浅</p>
          </div>
          <select className="m3-select-chip m3-settings-select" aria-label="我的水平（尚未开放）" disabled defaultValue="">
            <option value="">未设置</option>
          </select>
        </div>
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><MessageSquare /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">回复长度</p>
          </div>
          <div className="m3-cbg" role="group" aria-label="回复长度（尚未开放）">
            {['简短', '默认', '详细'].map((length) => <button key={length} type="button" disabled>{length}</button>)}
          </div>
        </div>
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><Gauge /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">导师模式</p>
            <p className="m3-settings-row-sub">一步步讲解，回答后追问一个检验理解的问题</p>
          </div>
          <button type="button" role="switch" aria-checked="false" className="m3-switch" aria-label="默认开启导师模式（尚未开放）" disabled />
        </div>
      </div>
    </section>
  )
}
