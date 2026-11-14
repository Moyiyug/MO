import type { ResearchField } from '@/types/researchWorkspace'

export const researchFieldLabels: Record<ResearchField, string> = {
  question: '研究问题', comparison: '比较对象', metric: '判断依据', open_questions: '待决定',
  context: '研究场景', hypothesis: '待验证假设', constraints: '资源与限制',
}
