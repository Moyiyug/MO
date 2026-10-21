import { useEffect, useState, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkCjkFriendly from 'remark-cjk-friendly'
import remarkGfm from 'remark-gfm'
import rehypeSanitize from 'rehype-sanitize'
import { ExternalLink, GitBranch } from 'lucide-react'

import { cn } from '@/lib/utils'

import { rehypeCiteAttach, rehypeReadable, textOf, type HElement, type ReadableOptions } from './markdown/readable'

interface SafeMarkdownProps {
  markdown: string
  className?: string
  /** 行内引用：href（#cite-…）→ 悬停标题。命中时渲染为上标小号数字。 */
  citationTitles?: Record<string, string>
  /** 传入后，点击 #cite- 角标不再跳转，改为把 href 交给调用方。 */
  onCitationClick?: (href: string) => void
  /**
   * 阅读优化（模型输出用）：引用角标并到段尾、标识符只在首次出现时高亮；
   * disclosure 时只保留结论 + 至多 3 条要点，其余收进「展开详情」。
   */
  readable?: boolean | ReadableOptions
}

function headingIdFromChildren(children: ReactNode): string | undefined {
  const text = String(children).trim()
  if (text.startsWith('evidence-')) {
    return text
  }
  return undefined
}

function withoutMarkdownNode<P extends { node?: unknown }>({ node, ...props }: P) {
  void node
  return props
}

/** Markdown 安全渲染 — 必须 rehype-sanitize，禁止原始 HTML。外部链接添加 target=_blank。Mermaid 代码块显示图表标签。 */
const LONG_LINE = 76

let printHooked = false
/** Folded 「展开详情」 blocks must not vanish from print / PDF. */
function hookPrintExpansion() {
  if (printHooked || typeof window === 'undefined') return
  printHooked = true
  window.addEventListener('beforeprint', () => {
    document.querySelectorAll('details.mo-more').forEach((node) => node.setAttribute('open', ''))
  })
}

/** Code box with an optional wrap toggle for long lines. */
function CodeBox({ node, children, ...props }: { node?: unknown; children?: ReactNode }) {
  const [wrap, setWrap] = useState(false)
  const text = node ? textOf(node as HElement) : ''
  const long = text.split('\n').some((line) => line.length > LONG_LINE)
  return (
    <div className={cn('mo-codebox', wrap && 'is-wrap')}>
      {long ? (
        <button type="button" className="mo-codebox-wrap" aria-pressed={wrap} onClick={() => setWrap((value) => !value)}>
          {wrap ? '不换行' : '自动换行'}
        </button>
      ) : null}
      <pre className="my-3 overflow-x-auto" {...props}>
        {children}
      </pre>
    </div>
  )
}

export function SafeMarkdown({ markdown, className, citationTitles, onCitationClick, readable }: SafeMarkdownProps) {
  const readableOptions = readable ? (readable === true ? {} : readable) : null
  const folds = Boolean(readableOptions?.disclosure)
  useEffect(() => {
    if (folds) hookPrintExpansion()
  }, [folds])
  return (
    <div
      className={cn(
        'prose max-w-none',
        // MO 风格微调：标题
        'prose-headings:tracking-tight prose-headings:font-semibold',
        'prose-h1:text-2xl prose-h1:mt-8 prose-h1:mb-4',
        'prose-h2:text-xl prose-h2:border-b prose-h2:border-border prose-h2:pb-1 prose-h2:mt-6 prose-h2:mb-3',
        'prose-h3:text-lg prose-h3:mt-5 prose-h3:mb-2',
        // 段落行高
        'prose-p:leading-relaxed prose-p:my-2.5',
        // 链接
        'prose-a:text-primary prose-a:underline-offset-2',
        // 表格
        'prose-table:text-sm',
        'prose-th:bg-muted/50 prose-th:font-semibold',
        // 引用块
        'prose-blockquote:border-l-blue-300 prose-blockquote:text-muted-foreground',
        // 内联代码
        'prose-code:bg-muted prose-code:rounded prose-code:px-1',
        readableOptions && 'mo-read',
        className,
      )}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkCjkFriendly]}
        rehypePlugins={readableOptions ? [rehypeSanitize, [rehypeReadable, readableOptions]] : [rehypeSanitize, rehypeCiteAttach]}
        components={{
          h3: ({ children, ...props }) => {
            const id = headingIdFromChildren(children)
            return (
              <h3 id={id} {...props}>
                {children}
              </h3>
            )
          },
          a: ({ href, children, ...props }) => {
            if (href?.startsWith('#cite-')) {
              const title = citationTitles?.[href]
              const extra = typeof props.className === 'string' && props.className.includes('mo-cite-extra')
              return (
                <sup className={cn('mo-cite', extra && 'mo-cite-extra')}>
                  <a
                    href={href}
                    title={title}
                    aria-label={title ? `引用 ${String(children)}：${title}` : undefined}
                    onClick={onCitationClick ? (event) => { event.preventDefault(); onCitationClick(href) } : undefined}
                  >
                    {children}
                  </a>
                </sup>
              )
            }
            const isExternal = href && (href.startsWith('http://') || href.startsWith('https://'))
            return (
              <a
                href={href}
                target={isExternal ? '_blank' : undefined}
                rel={isExternal ? 'noopener noreferrer' : undefined}
                className="inline-flex items-center gap-0.5 text-primary underline underline-offset-2 hover:no-underline"
                {...props}
              >
                {children}
                {isExternal && <ExternalLink className="h-3 w-3 inline" aria-hidden />}
              </a>
            )
          },
          code: ({ className: codeClass, children, ...props }) => {
            const isBlock = codeClass?.startsWith('language-') || codeClass?.includes('mo-block-code')
            const isMermaid = Boolean(codeClass?.split(' ').includes('language-mermaid'))

            if (isMermaid) {
              // Mermaid 图表：显示带标签的代码块占位符
              return (
                <div className="my-4 rounded-lg border-2 border-dashed border-m3-info-line bg-m3-primary-selected p-4">
                  <div className="flex items-center gap-2 mb-2 text-m3-primary">
                    <GitBranch className="h-4 w-4" aria-hidden />
                    <span className="text-sm font-medium">Mermaid 图表</span>
                  </div>
                  <pre className="overflow-x-auto text-xs text-m3-on-primary-container/70 font-mono whitespace-pre-wrap">
                    {children}
                  </pre>
                  <p className="mt-2 text-xs text-m3-primary/70">
                    图表渲染功能即将上线，当前显示为原始代码。
                  </p>
                </div>
              )
            }

            return (
              <code
                className={
                  isBlock
                    ? `block bg-muted rounded-md p-3 text-sm font-mono overflow-x-auto ${codeClass ?? ''}`
                    : codeClass?.includes('mo-code-repeat')
                      ? 'mo-code-repeat'
                      : cn('mo-icode', !readableOptions && 'bg-muted rounded px-1.5 py-0.5 text-xs font-mono')
                }
                {...props}
              >
                {children}
              </code>
            )
          },
          pre: ({ node, children, ...props }) => (
            <CodeBox node={node} {...props}>
              {children}
            </CodeBox>
          ),
          table: (props) => (
            <div className="mo-md-table-wrap overflow-x-auto">
              <table {...withoutMarkdownNode(props)} />
            </div>
          ),
          th: (props) => {
            const { className, ...rest } = withoutMarkdownNode(props)
            return <th className={cn('min-w-[5.5rem] align-top', className)} {...rest} />
          },
          td: (props) => {
            const { className, ...rest } = withoutMarkdownNode(props)
            return <td className={cn('min-w-[5.5rem] align-top', className)} {...rest} />
          },
        }}
      >
        {markdown}
      </ReactMarkdown>
    </div>
  )
}
