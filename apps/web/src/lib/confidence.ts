export type ConfidenceLevel = 'high' | 'medium' | 'low'

export const CONFIDENCE_LABEL: Record<ConfidenceLevel, string> = {
  high: '高',
  medium: '中',
  low: '低',
}

/** strong → high, medium → medium, weak / missing / unknown → low. */
export function confidenceOf(strength: string): ConfidenceLevel {
  if (strength === 'strong') return 'high'
  if (strength === 'medium') return 'medium'
  return 'low'
}

export function confidenceDots(level: ConfidenceLevel): 1 | 2 | 3 {
  if (level === 'high') return 3
  if (level === 'medium') return 2
  return 1
}
