import { SourceCard, copyResponse } from './SourceCard.jsx'
import { useState } from 'react'
import { Check, Copy, Sparkles } from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

const markdownComponents = {
  a: ({ children }) => <span>{children}</span>,
  img: () => null,
  p: ({ children }) => <p className="my-2 leading-7">{children}</p>,
  h1: ({ children }) => <h3 className="my-3 text-lg font-semibold">{children}</h3>,
  h2: ({ children }) => <h3 className="my-3 text-lg font-semibold">{children}</h3>,
  h3: ({ children }) => <h4 className="my-3 font-semibold">{children}</h4>,
  ul: ({ children }) => <ul className="my-2 list-disc space-y-2 pl-5">{children}</ul>,
  ol: ({ children }) => <ol className="my-2 list-decimal space-y-2 pl-5">{children}</ol>,
  pre: ({ children }) => <pre className="my-3 overflow-x-auto rounded-lg bg-slate-100 p-3 text-xs">{children}</pre>,
  code: ({ children }) => <code className="font-mono text-[0.9em]">{children}</code>,
  table: ({ children }) => <div className="my-3 max-w-full overflow-x-auto"><table className="w-full border-collapse text-sm">{children}</table></div>,
  th: ({ children }) => <th className="border border-slate-200 bg-slate-50 p-2 text-left">{children}</th>,
  td: ({ children }) => <td className="border border-slate-200 p-2">{children}</td>,
}

export default function AssistantMessage({ message }) {
  const [copy, setCopy] = useState('')
  if (message.role === 'user') {
    return <article aria-label="Your question" className="ml-auto max-w-[92%] rounded-2xl rounded-br-md bg-teal-50 px-4 py-3 text-sm leading-6 text-slate-900">
      <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{message.content}</p>
    </article>
  }
  return <article aria-label="Assistant response" className="flex min-w-0 items-start gap-2.5">
    <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg bg-slate-900 text-teal-200">
      <Sparkles className="size-4" aria-hidden="true" />
    </span>
    <div className="min-w-0 flex-1">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-semibold text-slate-900">AFA Assistant</span>
        {message.status === 'answered' && <button type="button" aria-label="Copy response"
          className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-slate-600 hover:bg-slate-100"
          onClick={async () => {
            try { await copyResponse(message.content); setCopy('Copied') } catch { setCopy('Copy unavailable') }
          }}>
          {copy === 'Copied' ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
          <span role="status">{copy || 'Copy'}</span>
        </button>}
      </div>
      {message.status === 'insufficient' && <p className="mt-2 text-xs font-semibold text-amber-800">Insufficient evidence</p>}
      <div className="min-w-0 break-words text-sm text-slate-800 [overflow-wrap:anywhere]">
        <Markdown skipHtml urlTransform={() => ''} remarkPlugins={[remarkGfm]} components={markdownComponents}>
          {message.content}
        </Markdown>
      </div>
      {message.sources?.length > 0 && <section aria-label="Source references" className="mt-3">
        <h3 className="text-xs font-semibold text-slate-700">Sources from the indexed snapshots</h3>
        <ul className="mt-2 grid min-w-0 gap-2">
          {message.sources.map((source) => <SourceCard source={source}
            key={source.snapshot_id + ':' + source.file + ':' + source.start_line + ':' + source.end_line + ':' + source.evidence_id} />)}
        </ul>
      </section>}
    </div>
  </article>
}
