import { Brain, Cpu, Database, Globe, GraduationCap, Info, KeyRound, Lock, Route, ShieldCheck, type LucideIcon } from 'lucide-react'

export const SETTINGS_SECTIONS: Array<{ slug: string; label: string; icon: LucideIcon; hue: string }> = [
  { slug: 'learning', label: '学习偏好', icon: GraduationCap, hue: 'm3-hue-blue' },
  { slug: 'memory', label: '记忆', icon: Brain, hue: 'm3-hue-violet' },
  { slug: 'keys', label: 'API 密钥', icon: KeyRound, hue: 'm3-hue-blue' },
  { slug: 'network', label: '网络', icon: Globe, hue: 'm3-hue-green' },
  { slug: 'models', label: '模型', icon: Cpu, hue: 'm3-hue-violet' },
  { slug: 'routes', label: '模型分工', icon: Route, hue: 'm3-hue-amber' },
  { slug: 'permissions', label: '权限指南', icon: ShieldCheck, hue: 'm3-hue-green' },
  { slug: 'sandbox', label: '沙箱状态', icon: Lock, hue: 'm3-hue-amber' },
  { slug: 'data', label: '数据与存储', icon: Database, hue: 'm3-hue-rose' },
  { slug: 'about', label: '关于 MO', icon: Info, hue: 'm3-hue-code' },
]

export const SETTINGS_GROUPS = [
  { label: '个人偏好', sections: ['learning', 'memory'] },
  { label: '服务连接', sections: ['keys', 'network'] },
  { label: '运行信息', sections: ['models', 'routes', 'sandbox', 'data'] },
  { label: '帮助', sections: ['permissions', 'about'] },
]

const SECTION_SLUGS = new Set(SETTINGS_SECTIONS.map((section) => section.slug))

export function isSettingsSection(value: string | undefined): value is string {
  return Boolean(value && SECTION_SLUGS.has(value))
}
