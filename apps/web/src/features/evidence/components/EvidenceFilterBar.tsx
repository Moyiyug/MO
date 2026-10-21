import { FilterX, Search } from 'lucide-react'

import { ARTIFACT_TYPES, type ArtifactType } from '@/types'
import {
  EVIDENCE_STRENGTH_COPY,
  SOURCE_TYPE_COPY,
} from '@/lib/uiCopy'

import { ARTIFACT_PRESENTATIONS } from '@/features/research-artifacts/artifactPresentation'
import {
  DEFAULT_EVIDENCE_FILTERS,
  type EvidenceFilters,
} from '../evidenceFilters'

interface ClaimOption {
  id: string
  label: string
}

interface EvidenceFilterBarProps {
  filters: EvidenceFilters
  claimOptions: ClaimOption[]
  artifactOptions: ArtifactType[]
  onChange: (filters: EvidenceFilters) => void
}

const SOURCE_TYPES = Object.keys(SOURCE_TYPE_COPY)
const STRENGTHS = Object.keys(EVIDENCE_STRENGTH_COPY)

export function EvidenceFilterBar({
  filters,
  claimOptions,
  artifactOptions,
  onChange,
}: EvidenceFilterBarProps) {
  const update = <TKey extends keyof EvidenceFilters>(
    key: TKey,
    value: EvidenceFilters[TKey],
  ) => onChange({ ...filters, [key]: value })

  return (
    <div className="m3-evi-filters">
      <label className="m3-search">
        <span className="sr-only">搜索证据</span>
        <Search aria-hidden />
        <input
            type="search"
            aria-label="搜索证据"
            value={filters.search}
            placeholder="摘要、来源、定位或论断"
            onChange={(event) => update('search', event.target.value)}
        />
      </label>
      <div className="m3-evi-selects">
        <select
          aria-label="来源类型"
          className="m3-select-chip"
          value={filters.sourceType}
          onChange={(event) => update('sourceType', event.target.value as EvidenceFilters['sourceType'])}
        >
          <option value="all">全部来源</option>
          {SOURCE_TYPES.map((source) => <option key={source} value={source}>{SOURCE_TYPE_COPY[source].label}</option>)}
        </select>
        <select
          aria-label="证据强度"
          className="m3-select-chip"
          value={filters.strength}
          onChange={(event) => update('strength', event.target.value as EvidenceFilters['strength'])}
        >
          <option value="all">全部强度</option>
          {STRENGTHS.map((strength) => <option key={strength} value={strength}>{EVIDENCE_STRENGTH_COPY[strength].label}</option>)}
        </select>
        <select
          aria-label="关联论断"
          className="m3-select-chip"
          value={filters.claimId}
          onChange={(event) => update('claimId', event.target.value)}
        >
          <option value="all">全部论断</option>
          {claimOptions.map((claim) => <option key={claim.id} value={claim.id}>{claim.label}</option>)}
        </select>
        <select
          aria-label="关联产物"
          className="m3-select-chip"
          value={filters.artifactType}
          onChange={(event) => update('artifactType', event.target.value as EvidenceFilters['artifactType'])}
        >
          <option value="all">全部产物</option>
          {ARTIFACT_TYPES.filter((type) => artifactOptions.includes(type)).map((type) => (
            <option key={type} value={type}>{ARTIFACT_PRESENTATIONS[type].label}</option>
          ))}
        </select>
        <button
          type="button"
          className="m3-btn m3-btn--text m3-btn--sm"
          aria-label="清除证据筛选"
          title="清除筛选"
          onClick={() => onChange(DEFAULT_EVIDENCE_FILTERS)}
        >
          <FilterX aria-hidden />
          清除
        </button>
      </div>
    </div>
  )
}
