import type { StudioKind } from '@/types/notebook'

export const STUDIO_KINDS: { kind: StudioKind; label: string; hint: string; tone: string }[] = [
  { kind: 'study_guide', label: '学习指南', hint: '由浅入深的阅读路线', tone: 'blue' },
  { kind: 'principles', label: '核心原理', hint: '机制 + 代码 + 论文依据', tone: 'violet' },
  { kind: 'call_paths', label: '调用路径', hint: '可点击的路径图与走读', tone: 'teal' },
  { kind: 'glossary', label: '术语表', hint: '概念卡与代码位置', tone: 'amber' },
  { kind: 'faq', label: '常见问题', hint: '初学者最常问的问题', tone: 'rose' },
  { kind: 'quiz', label: '代码自测', hint: '带代码引用，可只复习错题', tone: 'green' },
]

export const STUDIO_LABEL: Record<string, string> = Object.fromEntries(STUDIO_KINDS.map((item) => [item.kind, item.label]))

export const STAGE_ORDER = ['collecting', 'generating', 'checking'] as const
export const STAGE_LABEL: Record<string, string> = {
  collecting: '检索勾选的来源',
  generating: '生成讲解',
  checking: '校验引用',
}
