import type { Lens } from '@/types/learningPreferences'

export interface LensOption {
  value: Lens
  label: string
  description: string
}

/** The three lenses have no rank. Copy matches the design contract. */
export const LENS_OPTIONS: readonly LensOption[] = [
  {
    value: 'engineering',
    label: '工程思路',
    description: '优先说明要解决的问题、模块职责、设计理由、替代方案和取舍，再用必要实现佐证',
  },
  {
    value: 'balanced',
    label: '均衡',
    description: '兼顾问题、设计动机、机制与关键实现',
  },
  {
    value: 'implementation',
    label: '实现细节',
    description: '优先说明控制流、数据结构、参数、文件/函数定位和边界条件，保留必要设计背景',
  },
]

export function lensOption(lens: Lens): LensOption {
  const found = LENS_OPTIONS.find((option) => option.value === lens)
  if (!found) throw new Error('unknown lens')
  return found
}
