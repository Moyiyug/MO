import type { ReactNode } from 'react'

/** Decorative identity for landing pages; operational workspaces keep compact headers. */
export function StudioPageHeader({ title, eyebrow, description, artwork, emblem, actions }: {
  title: string
  eyebrow: string
  description: string
  artwork?: string
  emblem?: ReactNode
  actions?: ReactNode
}) {
  return (
    <header className="m3-studio-page-header">
      <div className="m3-studio-page-copy">
        <p className="m3-studio-eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="m3-studio-page-description">{description}</p>
        {actions ? <div className="m3-studio-page-actions">{actions}</div> : null}
      </div>
      <div className="m3-studio-page-art" aria-hidden="true">
        {artwork ? <img src={artwork} alt="" width="280" height="200" /> : <div className="m3-studio-page-emblem">{emblem}</div>}
      </div>
    </header>
  )
}
