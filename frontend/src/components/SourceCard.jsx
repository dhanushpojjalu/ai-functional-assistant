import { ExternalLink, GitBranch } from 'lucide-react'

function verifiedUrl(source) {
  try {
    const link = new URL(source.url)
    const host = source.provider === 'GITHUB' ? 'github.com' : source.provider === 'GITLAB' ? 'gitlab.com' : ''
    const commit = source.commit_sha
    if (link.protocol === 'https:' && link.hostname === host && !link.username && !link.password && !link.port
      && /^[a-f0-9]{40}([a-f0-9]{24})?$/.test(commit) && link.pathname.includes('/blob/' + commit + '/')
      && /^#L[0-9]+-L?[0-9]+$/.test(link.hash)) return link.href
  } catch {
    return undefined
  }
  return undefined
}

export function SourceCard({ source }) {
  const url = verifiedUrl(source)
  const location = source.file + ':' + source.start_line + '–' + source.end_line
  return <li className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
    <div className="flex items-start gap-2">
      <span className="shrink-0 rounded-md bg-teal-100 px-1.5 py-0.5 text-xs font-semibold text-teal-900">{source.evidence_id}</span>
      <div className="min-w-0 flex-1">
        <p className="break-words text-xs font-medium text-slate-600">{source.repository}</p>
        {url ? <a className="inline-flex max-w-full items-start gap-1 text-sm font-semibold text-teal-800 hover:underline"
          href={url} target="_blank" rel="noopener noreferrer">
          <span className="break-all">{location}</span><ExternalLink aria-hidden="true" className="ml-1 mt-0.5 size-3.5 shrink-0" />
        </a> : <p className="break-all text-sm font-medium">{location}</p>}
        <p className="mt-1 break-all text-xs text-slate-500"><GitBranch aria-hidden="true" className="mr-1 inline size-3" />
          {source.branch} · <abbr title={source.commit_sha}>{source.commit_sha.slice(0, 12)}</abbr></p>
      </div>
    </div>
    {source.excerpt && <details className="mt-2 text-xs text-slate-600">
      <summary className="cursor-pointer font-medium">Source excerpt</summary>
      <pre className="mt-2 overflow-x-auto whitespace-pre-wrap break-all rounded-md bg-white p-2.5 text-slate-800">{source.excerpt}</pre>
    </details>}
  </li>
}

export async function copyResponse(text) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text)
  const input = document.createElement('textarea')
  input.value = text
  input.style.position = 'fixed'
  input.style.opacity = '0'
  document.body.append(input)
  const previous = document.activeElement
  try {
    input.select()
    if (!document.execCommand('copy')) throw new Error('Copy unavailable')
  } finally {
    input.remove()
    previous?.focus()
  }
}

