export type ResearchBriefSectionKey = 'question' | 'understanding' | 'method' | 'results' | 'conclusion' | 'next_steps'

export interface ResearchBriefSection {
  key: ResearchBriefSectionKey
  title: string
  content: string
  generated_content: string
  edited: boolean
}

export interface ResearchBrief {
  version: number
  updated_at: string
  sections: ResearchBriefSection[]
  markdown: string
  evidence_ids: string[]
  warnings: string[]
}

export interface ResearchBriefPatch {
  base_version: number
  sections: Partial<Record<ResearchBriefSectionKey, string | null>>
}
