/** Shared lens values. They match the API literals exactly. */

export const LENSES = ['engineering', 'balanced', 'implementation'] as const

export type Lens = (typeof LENSES)[number]

export interface LensSnapshot {
  schema_version: 1
  lens: Lens
}

export interface LearningPreferences {
  lens: Lens
  revision: number
}

export interface LearningPreferencesPatch {
  lens: Lens
  expected_revision: number
}
