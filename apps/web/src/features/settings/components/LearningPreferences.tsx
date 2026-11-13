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
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { LensSelector } from '@/features/notebook/LensSelector'
import { lensOption } from '@/features/notebook/lens'
import type { ChatMode, Lens, Level, ResponseLength } from '@/types/learningPreferences'

type OtherField = 'level' | 'response_length' | 'chat_mode'
const LEVELS: { value: Level; label: string }[] = [
  { value: 'beginner', label: '入门' },
  { value: 'intermediate', label: '有基础' },
  { value: 'expert', label: '专家' },
]
const LENGTHS: { value: ResponseLength; label: string }[] = [
  { value: 'shorter', label: '简短' },
  { value: 'default', label: '默认' },
  { value: 'longer', label: '详细' },
]

type Phase = 'idle' | 'saving' | 'saved' | 'conflict' | 'unknown' | 'error'
const feedbackState = { saving: 'pending', saved: 'success', conflict: 'conflict', unknown: 'unknown', error: 'submit-error' } as const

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

  async function saveOther(field: OtherField, value: Level | ResponseLength | ChatMode) {
    if (!server || phase === 'saving' || server[field] === value) return
    setPhase('saving')
    setMessage('保存中')
    try {
      await patch.mutateAsync({ [field]: value, expected_revision: server.revision })
      setPhase('saved')
      setMessage('已保存。之后新建的笔记本使用这一偏好。')
    } catch (error) {
      if (isConflict(error)) {
        setPhase('conflict')
        setMessage(publicDetail(error, '设置已在其他页面修改，请载入最新设置后重试。'))
        return
      }
      setPhase('error')
      setMessage(publicDetail(error, '没有保存。已保存的默认偏好未改变。'))
    }
  }

  const otherDisabled = !server || phase === 'saving' || phase === 'unknown' || phase === 'conflict'

  return (
    <section id="settings-learning" className="m3-settings-section" aria-labelledby="settings-learning-title">
      <h2 id="settings-learning-title" className="m3-settings-h2">学习偏好</h2>
      <p className="m3-settings-lead">新建笔记本时的默认设置，改动只影响之后新建的笔记本；已有笔记本在各自的设置里调整。</p>
      <h3 className="m3-settings-h3">新建笔记本的默认值</h3>
      <div className="m3-card m3-settings-card">
        <div className="m3-settings-row m3-settings-row--top m3-settings-row--stack">
          <span className="m3-settings-row-icon" aria-hidden><Lightbulb /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">关注视角</p>
            <p className="m3-settings-row-sub">回答偏重设计思路还是实现细节，已有笔记本可单独调整</p>
          {query.isPending && !server ? <ActionFeedback state="loading" title="正在读取学习偏好" /> : null}
          {query.isError ? (
            <ActionFeedback
              state={server ? 'stale' : 'read-error'}
              description={server ? '仍显示上次读取的学习偏好。' : '学习偏好读取失败，请重试。'}
              action={<Button variant="outline" size="sm" onClick={() => void query.refetch()}>{server ? '重试读取' : '重试'}</Button>}
            />
          ) : null}
          {server && shown ? (
            <div className="m3-settings-row-control"><LensSelector
              value={shown}
              variant="list"
              onChange={(lens) => void select(lens)}
              disabled={phase === 'saving' || phase === 'unknown'}
            /></div>
          ) : null}
          </div>
        </div>
        {server && draft && draft !== server.lens ? (
          <p className="m3-settings-row-sub">已保存的默认偏好仍是{lensOption(server.lens).label}。待应用：{lensOption(draft).label}。</p>
        ) : null}
        {message && phase !== 'idle' ? (
          <ActionFeedback
            state={feedbackState[phase]}
            description={message}
            action={
              phase === 'error' && draft ? (
                <Button variant="outline" size="sm" onClick={() => void select(draft)}>重试保存</Button>
              ) : phase === 'conflict' ? (
                <Button variant="outline" size="sm" onClick={() => void loadLatest()}>载入最新设置</Button>
              ) : phase === 'unknown' && draft && server ? (
                <Button variant="outline" size="sm" onClick={() => void reconcile(draft, server.revision)}>重新确认</Button>
              ) : null
            }
          />
        ) : null}
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><GraduationCap /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">我的水平</p>
            <p className="m3-settings-row-sub">决定术语解释的深浅</p>
          </div>
          <select
            className="m3-select-chip m3-settings-select"
            aria-label="我的水平"
            disabled={otherDisabled}
            value={server?.level ?? 'intermediate'}
            onChange={(event) => void saveOther('level', event.target.value as Level)}
          >
            {LEVELS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
          </select>
        </div>
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><MessageSquare /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">回复长度</p>
          </div>
          <div className="m3-cbg" role="group" aria-label="回复长度">
            {LENGTHS.map((item) => (
              <button
                key={item.value}
                type="button"
                aria-pressed={server?.response_length === item.value}
                className={server?.response_length === item.value ? 'is-on' : undefined}
                disabled={otherDisabled}
                onClick={() => void saveOther('response_length', item.value)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><Gauge /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">导师模式</p>
            <p className="m3-settings-row-sub">一步步讲解，回答后追问一个检验理解的问题</p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={server?.chat_mode === 'tutor'}
            className="m3-switch"
            aria-label="默认开启导师模式"
            disabled={otherDisabled}
            onClick={() => void saveOther('chat_mode', server?.chat_mode === 'tutor' ? 'default' : 'tutor')}
          />
        </div>
      </div>
    </section>
  )
}
