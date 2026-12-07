import { ChevronDown, GitBranch } from 'lucide-react'

export function ScopePicker({ repositories, scope, onChange, disabled }) {
  return <details className="min-w-0 rounded-xl border border-slate-200 bg-white">
    <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-sm font-medium text-slate-700">
      <GitBranch className="size-4 shrink-0 text-teal-700" aria-hidden="true" />
      <span className="min-w-0 flex-1 break-words">{scope === null ? 'All analyzed repositories' : scope.length + ' repositories selected'}</span>
      <ChevronDown className="size-4 shrink-0" aria-hidden="true" />
    </summary>
    <fieldset disabled={disabled} className="space-y-2 border-t border-slate-100 p-3 text-sm">
      <legend className="sr-only">Repository scope</legend>
      <label className="flex items-center gap-2 font-medium">
        <input type="checkbox" className="size-4 accent-teal-700" checked={scope === null} onChange={(event) => onChange(event.target.checked ? null : [])} />
        All analyzed repositories
      </label>
      {repositories.map((repository) => <label key={repository.repository_id} className="flex min-w-0 items-start gap-2 pl-3">
        <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-teal-700" checked={scope?.includes(repository.repository_id) ?? false}
          disabled={scope !== null && scope.length >= 20 && !scope.includes(repository.repository_id)}
          onChange={(event) => onChange(event.target.checked ? [...(scope ?? []), repository.repository_id]
            : scope.filter((id) => id !== repository.repository_id))} />
        <span className="break-all">{repository.repository} <span className="text-xs text-slate-500">· {repository.branch}</span></span>
      </label>)}
    </fieldset>
  </details>
}

