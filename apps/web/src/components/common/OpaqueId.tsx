import { Check, Copy } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

const OPAQUE_ID = /^[0-9a-f]{24,64}$/i

export function isOpaqueId(value: string): boolean {
  return OPAQUE_ID.test(value.trim())
}

/** 把长哈希藏到复制图标后面；非哈希文本原样显示。 */
export function OpaqueId({ value, label = '内部 ID' }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<number | null>(null)
  useEffect(() => () => { if (timer.current !== null) window.clearTimeout(timer.current) }, [])
  if (!isOpaqueId(value)) return <>{value}</>
  return (
    <span className="inline-flex items-center gap-1">
      <span>{label}</span>
      <button
        type="button"
        aria-label={`复制${label}`}
        title={`复制${label}`}
        onClick={() => {
          void navigator.clipboard?.writeText(value)
          setCopied(true)
          if (timer.current !== null) window.clearTimeout(timer.current)
          timer.current = window.setTimeout(() => setCopied(false), 1500)
        }}
      >
        {copied ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
      </button>
    </span>
  )
}
