import type { RepoTreeNode } from '@/types/notebook'

/** Group repo tree nodes by their server-side group label, keeping first-seen order. */
export function groupNodes(nodes: RepoTreeNode[]): [string, RepoTreeNode[]][] {
  const groups = new Map<string, RepoTreeNode[]>()
  for (const node of nodes) {
    const list = groups.get(node.group) ?? []
    list.push(node)
    groups.set(node.group, list)
  }
  return [...groups.entries()]
}
