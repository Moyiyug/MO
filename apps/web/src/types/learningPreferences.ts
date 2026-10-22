/** Shared lens values. They match the API literals exactly. */

export const LENSES = ['engineering', 'balanced', 'implementation'] as const

export type Lens = (typeof LENSES)[number]

export interface LensSnapshot {
  schema_version: 1
  lens: Lens
}

export type Level = 'beginner' | 'intermediate' | 'expert'
export type ResponseLength = 'shorter' | 'default' | 'longer'
export type ChatMode = 'default' | 'tutor'

export interface LearningPreferences {
  lens: Lens
  level: Level
  response_length: ResponseLength
  chat_mode: ChatMode
  revision: number
}

export interface LearningPreferencesPatch {
  lens?: Lens
  level?: Level
  response_length?: ResponseLength
  chat_mode?: ChatMode
  expected_revision: number
}
