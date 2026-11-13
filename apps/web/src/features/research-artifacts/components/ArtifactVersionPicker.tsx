interface ArtifactVersionPickerProps {
  versions: number[]
  selectedVersion: number
  onChange: (version: number) => void
}

export function ArtifactVersionPicker({ versions, selectedVersion, onChange }: ArtifactVersionPickerProps) {
  const ordered = [...new Set(versions)].sort((left, right) => right - left)
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-[var(--m3-on-surface-variant)]">历史版本</span>
      <select
        aria-label="选择产物版本"
        className="h-9 border border-input bg-background px-3 text-sm"
        value={selectedVersion}
        onChange={(event) => onChange(Number(event.target.value))}
      >
        {ordered.map((version) => <option key={version} value={version}>版本 {version}</option>)}
      </select>
    </label>
  )
}
