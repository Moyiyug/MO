import { Atom, BookOpen, Hammer, Layers, ListChecks, MessageCircleQuestion, Network, type LucideIcon } from 'lucide-react'

import type { StudioKind } from '@/types/notebook'

/** Studio tools (AUDIT §2.4/§2.5): each keeps its own hue — tile, generating sweep, list icon and viewer accent. */
export const STUDIO_KINDS: { kind: StudioKind; label: string; hint: string; tone: string; Icon: LucideIcon }[] = [
  { kind: 'study_guide', label: '学习指南', hint: '由浅入深的阅读路线', tone: 'blue', Icon: BookOpen },
  { kind: 'principles', label: '核心原理', hint: '机制 + 代码 + 论文依据', tone: 'violet', Icon: Atom },
  { kind: 'call_paths', label: '调用路径', hint: '可点击的路径图与走读', tone: 'teal', Icon: Network },
  { kind: 'glossary', label: '术语卡片', hint: '可翻面的概念卡与代码位置', tone: 'amber', Icon: Layers },
  { kind: 'faq', label: '常见问题', hint: '初学者最常问的问题', tone: 'rose', Icon: MessageCircleQuestion },
  { kind: 'quiz', label: '代码自测', hint: '带代码引用，可只复习错题', tone: 'green', Icon: ListChecks },
  { kind: 'practices', label: '工程实践拆解', hint: '值得学的做法、取舍与适用边界', tone: 'indigo', Icon: Hammer },
]

export const STUDIO_LABEL: Record<string, string> = Object.fromEntries(STUDIO_KINDS.map((item) => [item.kind, item.label]))
export const STUDIO_BY_KIND: Record<string, (typeof STUDIO_KINDS)[number]> = Object.fromEntries(STUDIO_KINDS.map((item) => [item.kind, item]))

export const STAGE_ORDER = ['collecting', 'generating', 'checking'] as const
export const STAGE_LABEL: Record<string, string> = {
  collecting: '检索勾选的来源',
  generating: '生成讲解',
  checking: '校验引用',
}
