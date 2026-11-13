import { createContext, useContext, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkCjkFriendly from 'remark-cjk-friendly'
import remarkGfm from 'remark-gfm'
import rehypeSanitize from 'rehype-sanitize'
import { ExternalLink, GitBranch } from 'lucide-react'

import { cn } from '@/lib/utils'

import { rehypeReadable, textOf, type HElement, type HRoot, type ReadableOptions } from './markdown/readable'

interface SafeMarkdownProps {
  markdown: string
  className?: string
  /** 行内引用：href（#cite-…）→ 悬停标题。命中时渲染为上标小号数字。 */
  citationTitles?: Record<string, string>
  citationsPending?: boolean
  /** Optional app-owned decoration of the sanitized tree. */
  decorate?: (tree: HRoot) => void
  /** 传入后，点击 #cite- 角标不再跳转，改为把 href 交给调用方。 */
  onCitationClick?: (href: string) => void
  /**
   * 阅读优化（模型输出用）：相邻引用就地成组、标识符只在首次出现时高亮；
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

let printHooked = false
/** Folded 「展开详情」 blocks must not vanish from print / PDF. */
function hookPrintExpansion() {
  if (printHooked || typeof window === 'undefined') return
  printHooked = true
  window.addEventListener('beforeprint', () => {
    document.querySelectorAll('details.mo-more').forEach((node) => node.setAttribute('open', ''))
  })
}

const CodeBox: NonNullable<Components['pre']> = ({ node, children, ...props }) => {
  const scroller = useRef<HTMLPreElement>(null)
  const latestCopy = useRef(0)
  const [wrap, setWrap] = useState(false)
  const [overflows, setOverflows] = useState(false)
  const [copyResult, setCopyResult] = useState<{ text: string; status: 'copied' | 'failed' } | null>(null)
  // Markdown's HTML renderer appends a final newline to code blocks.
  const text = node ? textOf(node as HElement).replace(/\n$/, '') : ''
  const copyState = copyResult?.text === text ? copyResult.status : 'idle'
  useLayoutEffect(() => {
    const pre = scroller.current
    if (!pre || wrap) return
    const measure = () => setOverflows(pre.scrollWidth > pre.clientWidth)
    measure()
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : undefined
    observer?.observe(pre)
    return () => observer?.disconnect()
  }, [text, wrap])

  async function copy() {
    const attempt = ++latestCopy.current
    try {
      await navigator.clipboard.writeText(text)
      if (attempt === latestCopy.current) setCopyResult({ text, status: 'copied' })
    } catch {
      if (attempt === latestCopy.current) setCopyResult({ text, status: 'failed' })
    }
  }

  return (
    <div className={cn('mo-codebox', wrap && 'is-wrap')}>
      <div className="m3-code-toolbar">
        {overflows || wrap ? (
          <button type="button" aria-pressed={wrap} onClick={() => setWrap((value) => !value)}>自动换行</button>
        ) : null}
        <button type="button" aria-label="复制代码" onClick={() => void copy()}>
          {copyState === 'copied' ? '已复制' : '复制代码'}
        </button>
        <span role="status" className={copyState === 'failed' ? undefined : 'sr-only'}>
          {copyState === 'copied' ? '代码已复制' : copyState === 'failed' ? '复制失败，请选中代码手动复制。' : ''}
        </span>
      </div>
      <pre ref={scroller} tabIndex={overflows && !wrap ? 0 : undefined} {...props}>
        {children}
      </pre>
    </div>
  )
}

const MarkdownSpan: NonNullable<Components['span']> = ({ className, children, ...props }) => {
  const [expanded, setExpanded] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const id = useId()
  const content = withoutMarkdownNode(props)
  if (className !== 'mo-cite-group' || !Array.isArray(children) || children.length <= 3) {
    return <span className={className} {...content}>{children}</span>
  }
  const extra = children.slice(2)
  return (
    <span className={className} {...content} onKeyDown={(event) => {
      if (event.key !== 'Escape' || !expanded) return
      event.stopPropagation()
      setExpanded(false)
      trigger.current?.focus({ preventScroll: true })
    }}>
      {children.slice(0, 2)}
      <button ref={trigger} type="button" className="m3-cite-more" aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded((open) => !open)}>
        另 {extra.length} 处
      </button>
      <span id={id} hidden={!expanded} className="m3-cite-extra">{extra}</span>
    </span>
  )
}

const CitationContext = createContext<Pick<SafeMarkdownProps, 'citationTitles' | 'citationsPending' | 'onCitationClick'>>({})

const components: Components = {
  span: MarkdownSpan,
  h3: ({ children, ...props }) => {
    const id = headingIdFromChildren(children)
    return (
      <h3 id={id} {...props}>
        {children}
      </h3>
    )
  },
  a: function MarkdownLink({ href, children, ...props }) {
    const { citationTitles, citationsPending, onCitationClick } = useContext(CitationContext)
    if (href?.startsWith('#cite-')) {
      const title = citationTitles?.[href]
      return (
        <sup className="mo-cite">
          <a
            href={citationsPending ? undefined : href}
            data-citation-pending={citationsPending || undefined}
            aria-label={citationsPending ? `待核对引用 ${String(children)}` : title ? `引用 ${String(children)}：${title}` : undefined}
            onClick={!citationsPending && onCitationClick ? (event) => {
              event.preventDefault()
              event.currentTarget.focus({ preventScroll: true })
              onCitationClick(href)
            } : undefined}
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
        className="m3-reading-link"
        {...withoutMarkdownNode(props)}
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
          <pre className="overflow-x-auto whitespace-pre-wrap">
            {children}
          </pre>
          <p className="mt-2 m3-label-text">
            图表渲染功能即将上线，当前显示为原始代码。
          </p>
        </div>
      )
    }

    return (
      <code
        className={
          isBlock
            ? codeClass
            : codeClass?.includes('mo-code-repeat')
              ? 'mo-code-repeat'
              : 'mo-icode'
        }
        {...withoutMarkdownNode(props)}
      >
        {children}
      </code>
    )
  },
  pre: CodeBox,
  table: (props) => (
    <div className="mo-md-table-wrap" role="region" aria-label="表格" tabIndex={0}>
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
}

export function SafeMarkdown({ markdown, className, citationTitles, citationsPending = false, onCitationClick, readable, decorate }: SafeMarkdownProps) {
  const readableOptions = readable ? (readable === true ? {} : readable) : null
  const folds = Boolean(readableOptions?.disclosure)
  useEffect(() => {
    if (folds) hookPrintExpansion()
  }, [folds])
  return (
    <div className={cn('m3-reading prose', readableOptions && 'mo-read', className)}>
      <CitationContext.Provider value={{ citationTitles, citationsPending, onCitationClick }}>
        <ReactMarkdown
          remarkPlugins={[remarkGfm, remarkCjkFriendly]}
          rehypePlugins={[rehypeSanitize, [rehypeReadable, { ...readableOptions, plain: !readableOptions, decorate }]]}
          components={components}
        >
          {markdown}
        </ReactMarkdown>
      </CitationContext.Provider>
    </div>
  )
}
