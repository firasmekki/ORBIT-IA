import { isValidElement, useRef, type ReactNode } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkBreaks from 'remark-breaks'
import remarkGfm from 'remark-gfm'
import { normalizeMarkdown } from '../lib/markdown'
import { IconCopy } from './Icons'
import { useToast } from './toastContext'

/** A fenced code block: its language, a copy button, horizontal scroll. */
function CodeBlock({ children }: { children?: ReactNode }) {
  const preRef = useRef<HTMLPreElement>(null)
  const toast = useToast()
  const className = isValidElement<{ className?: string }>(children) ? (children.props.className ?? '') : ''
  const language = /language-([\w+-]+)/.exec(className)?.[1]

  async function copy() {
    try {
      await navigator.clipboard.writeText(preRef.current?.innerText ?? '')
      toast('Code copié.', 'success')
    } catch {
      toast('Impossible de copier le code.', 'error')
    }
  }

  return (
    <div className="md-code">
      <div className="md-code-bar">
        <span>{language ?? 'code'}</span>
        <button type="button" onClick={copy} aria-label="Copier le code">
          <IconCopy size={13} /> Copier
        </button>
      </div>
      <pre ref={preRef}>{children}</pre>
    </div>
  )
}

// Raw HTML in an answer is shown as text, never interpreted (react-markdown's
// default): a document quoted by the model can never inject markup.
const components: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ),
  // Wide tables scroll inside the answer instead of overflowing the page.
  table: ({ children }) => (
    <div className="md-table-wrap">
      <table>{children}</table>
    </div>
  ),
  pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
}

/** Every assistant answer goes through this one renderer: headings, lists,
 * bold/italics, tables (GFM), links, quotes, code blocks, and the model's
 * single line breaks kept as line breaks. */
export function MarkdownMessage({ content, streaming = false }: { content: string; streaming?: boolean }) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]} components={components}>
        {normalizeMarkdown(content, { streaming })}
      </ReactMarkdown>
    </div>
  )
}
