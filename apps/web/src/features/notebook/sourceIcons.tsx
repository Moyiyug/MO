import { BookOpenText, FileText, FolderGit2, Globe, NotebookPen, ScrollText, Type } from 'lucide-react'

import type { NotebookSourceKind } from '@/types/notebook'

export function SourceKindIcon({ kind, className = 'size-4' }: { kind: NotebookSourceKind; className?: string }) {
  const Icon =
    kind === 'repo' ? FolderGit2 : kind === 'paper' ? BookOpenText : kind === 'task' ? ScrollText : kind === 'url' ? Globe : kind === 'file' ? FileText : kind === 'note' ? NotebookPen : Type
  return <Icon aria-hidden="true" className={className} />
}
