import type { ExperimentDesign, ExperimentReview } from './experimentDesign'
import type { ResearchDraft } from './researchWorkspace'

export type ProposalStage = 'intake' | 'landscape' | 'converge' | 'vet' | 'contract'
export type ProposalDepth = 'fast' | 'deep'
export type ProposalMode = 'discussion' | 'guided'

export interface ProposalQuestion {
  id: string
  question: string
  options: string[]
  recommended_answer: string
  why: string
  kind: 'choice' | 'text' | 'why'
}

export interface ProposalFrontier {
  stage: ProposalStage
  round: number
  questions: ProposalQuestion[]
  open: boolean
}

export interface ProposalAnswered {
  id: string
  stage: ProposalStage
  question: string
  answer: string
  source: 'user' | 'default'
}

export interface ScanItem {
  id: string
  kind: 'paper' | 'repo'
  title: string
  url?: string | null
  year?: number | null
  summary: string
  reliability?: 'reliable' | 'unreliable' | 'unknown'
}

export type LandscapeLabel = 'interested' | 'irrelevant' | 'confusing'

export interface LandscapeItem {
  id: string
  family: string
  title: string
  summary: string
  refs: string[]
  representative: string[]
  label: LandscapeLabel | null
}

export interface BackgroundGap {
  id: string
  concept: string
  reason: string
  status: 'open' | 'gap' | 'mastered'
  origin: string
}

export interface GuidedOffer {
  status: 'pending' | 'accepted' | 'declined'
  topic: string
  reason?: string
  node_id?: string | null
  gap_id?: string | null
  prompt_zh?: string
}

export type MapEdgeKind = 'prereq' | 'related' | 'parallel'

export interface MapEdge {
  id: string
  source: string
  target: string
  kind: MapEdgeKind
}

export interface MapNode {
  id: string
  label: string
  summary: string
  prereqs: string[]
  related?: string[]
  parallel?: string[]
  cluster?: string | null
  status: 'untested' | 'mastered' | 'gap'
  attempts: number
  last_answer: number | null
  question: { stem: string; options: string[]; answer_index?: number; explain?: string }
}

export interface KnowledgeMapData {
  nodes: MapNode[]
  edges?: MapEdge[]
}

export interface Critique {
  id: string
  kind: 'novelty' | 'feasibility' | 'falsifiability' | 'scope' | 'contrarian'
  severity: 'low' | 'medium' | 'high'
  text: string
  evidence: string[]
  resolution: 'accepted' | 'rebutted' | 'assumption' | null
}

export interface Direction {
  id: string
  title: string
  summary: string
  research_question: string
  critiques: Critique[]
  recommended: boolean
}

export interface ResearchContract {
  research_question: string
  scope: string[]
  inclusion_criteria: string[]
  exclusion_criteria: string[]
  success_criteria: string[]
  assumptions: string[]
  unknowns: string[]
  must_cover: string[]
  version?: number
}

export type ProposalContractPatch = Partial<Omit<ResearchContract, 'version'>> & {
  experiment_design?: ExperimentDesign
  experiment_design_required?: boolean
}

export interface TaskProposal {
  id: string
  title: string
  goal: string
  template: string
  research_mode: 'repo' | 'paper_only'
  repo_urls: string[]
  paper_urls: string[]
  task_id: string | null
}

export interface ProposalView {
  mode?: ProposalMode
  research?: ResearchDraft
  id: string
  conversation_id: string
  depth: ProposalDepth
  stage: ProposalStage
  status: string
  seed: string
  round_count: number
  limits: { stage_rounds: number; total_rounds: number; per_round: number; directions: number[] }
  stages: { id: ProposalStage; label: string; state: 'done' | 'active' | 'todo' | 'stale'; rounds: number }[]
  gate: { ok: boolean; reason: string | null; can_force?: boolean; can_derive?: boolean }
  intake: { motivation?: string; constraints?: string[]; seeds?: string[]; audience?: string }
  frontier: ProposalFrontier | null
  answered: ProposalAnswered[]
  scan: ScanItem[]
  landscape: LandscapeItem[]
  gaps: BackgroundGap[]
  guided_offer?: GuidedOffer | null
  knowledge_map: KnowledgeMapData
  directions: Direction[]
  chosen_direction: string | null
  contract: ResearchContract
  experiment_design?: ExperimentDesign
  experiment_review?: ExperimentReview
  contract_versions: { version: number; at: string; contract?: ResearchContract & {
    direction?: string | null
    experiment_design?: ExperimentDesign; experiment_review?: ExperimentReview
  } }[]
  task_proposals: TaskProposal[]
  stale: ProposalStage[]
  rounds: Record<string, number>
  result?: unknown
}

export interface ProposalSummary {
  mode?: ProposalMode
  id: string
  conversation_id: string
  title: string
  stage: ProposalStage
  depth: ProposalDepth
  seed: string
  direction: string | null
  task_count: number
  updated_at: string
}

export interface CheckpointResult {
  node_id: string
  correct: boolean
  status: MapNode['status']
  answer_index: number
  explain: string
  your_answer: string | null
  correct_answer: string
}
