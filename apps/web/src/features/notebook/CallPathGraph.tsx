import { ArrowDown } from 'lucide-react'

import type { CallPathGraph as Graph } from '@/types/notebook'

export interface CallPathGraphProps {
  graph: Graph
  onAsk: (question: string) => void
  onOpenRef: (ref: string) => void
}

/** Call-path map (replaces NotebookLM's mind map): click a node to have it explained in chat. */
export function CallPathGraph({ graph, onAsk, onOpenRef }: CallPathGraphProps) {
  return (
    <div className="mo-callgraph" aria-label="调用路径图">
      {graph.paths.map((path) => (
        <section key={`${path.repo}:${path.title}`} className="mo-callgraph-path">
          <header>
            <span className="mo-callgraph-kicker">{path.repo}</span>
            <h4>{path.title}</h4>
          </header>
          <ol>
            {path.steps.map((step, index) => (
              <li key={`${step.order}:${step.symbol}`}>
                <div className="mo-callgraph-node">
                  <span className="mo-callgraph-order">{step.order}</span>
                  <button
                    type="button"
                    className="mo-callgraph-main"
                    onClick={() =>
                      onAsk(
                        `在「${path.title}」路径中，第 ${step.order} 步 \`${step.symbol ?? step.title}\`${step.path ? `（${step.path}）` : ''}做了什么？输入输出是什么，为什么这样设计？请引用代码。`,
                      )
                    }
                    title="在对话里讲解这一步"
                  >
                    <b>{step.title}</b>
                    {step.symbol ? <code>{step.symbol}</code> : null}
                  </button>
                  {step.ref ? (
                    <button type="button" className="mo-callgraph-ref" onClick={() => onOpenRef(step.ref!)} aria-label={`查看代码 ${step.ref}`}>
                      {step.ref}
                    </button>
                  ) : null}
                </div>
                {index < path.steps.length - 1 ? <ArrowDown className="mo-callgraph-arrow size-3.5" aria-hidden="true" /> : null}
              </li>
            ))}
          </ol>
        </section>
      ))}
      <p className="mo-nb-muted text-xs">点节点：在对话中讲解这一步；点 S 标签：在左栏打开代码。</p>
    </div>
  )
}
