import { useRepoTree, useUpdateRepoTree } from '@/api/notebooks'
import { Check } from '@/components/ui/check'
import { Skeleton } from '@/components/ui/loading'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { NotebookSource } from '@/types/notebook'

import { groupNodes } from './repoTree'


/** Fine-grained file selection (shown in the source reader for a repo). */
export function RepoTreeView({ notebookId, source }: { notebookId: string; source: NotebookSource }) {
  const tree = useRepoTree(notebookId, source.id)
  const update = useUpdateRepoTree()
  const openSourcePreview = useAgentUiStore((state) => state.openSourcePreview)
  if (tree.isLoading) return <Skeleton shape="rows" />
  if (!tree.data) return null
  const disabled = tree.data.nodes.filter((node) => !node.enabled).map((node) => node.key)
  const toggle = (keys: string[], on: boolean) => {
    const next = new Set(disabled)
    for (const key of keys) {
      if (on) next.delete(key)
      else next.add(key)
    }
    update.mutate({ notebookId, sourceId: source.id, disabled: [...next] })
  }
  return (
    <div className="mo-nb-tree" aria-label={`${source.title} 文件选择`}>
      {groupNodes(tree.data.nodes).map(([group, nodes]) => (
        <div key={group} className="mo-nb-tree-group">
          <label className="mo-nb-tree-group-head">
            <span>{group} <em>{nodes.length}</em></span>
            <Check aria-label={`使用 ${group} 全部`} checked={nodes.every((node) => node.enabled)} onChange={(event) => toggle(nodes.map((node) => node.key), event.target.checked)} />
          </label>
          <ul>
            {nodes.map((node) => (
              <li key={node.key} className={node.enabled ? '' : 'is-off'}>
                <button type="button" className="mo-nb-tree-node" title={node.role ?? node.label} onClick={() => openSourcePreview({ notebookId, sourceId: source.id, highlightRef: node.refs[0] ?? null })}>
                  <span className="truncate">{node.kind === 'file' ? node.label.split('/').pop() : node.label}</span>
                  {node.kind === 'file' && node.role ? <span className="mo-nb-tree-role">{node.role}</span> : null}
                </button>
                <Check aria-label={`使用 ${node.label}`} checked={node.enabled} onChange={(event) => toggle([node.key], event.target.checked)} />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}
