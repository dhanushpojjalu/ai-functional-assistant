import { useEffect, useId, useRef } from 'react'
import { ChevronRight, CircleAlert, FolderClosed, X } from 'lucide-react'
import { Link } from 'react-router-dom'

import { panelClass, primaryClass, secondaryClass } from './ProjectControls.jsx'

const statuses = {
  CONNECTED: ['Connected', 'bg-teal-50 text-teal-800 ring-teal-100'],
  VALIDATION_FAILED: ['Validation failed', 'bg-rose-50 text-rose-800 ring-rose-100'],
  NOT_VALIDATED: ['Not validated', 'bg-slate-100 text-slate-700 ring-slate-200'],
  APPROVED: ['Approved', 'bg-teal-50 text-teal-800 ring-teal-100'],
  PENDING: ['Pending', 'bg-amber-50 text-amber-900 ring-amber-100'],
  REJECTED: ['Rejected', 'bg-rose-50 text-rose-800 ring-rose-100'],
  queued: ['Queued', 'bg-amber-50 text-amber-900 ring-amber-100'],
  running: ['Running', 'bg-sky-50 text-sky-900 ring-sky-100'],
  completed: ['Completed', 'bg-teal-50 text-teal-800 ring-teal-100'],
  failed: ['Failed', 'bg-rose-50 text-rose-900 ring-rose-100'],
}

export function StatusBadge({ status }) {
  const [label, colors] = statuses[status] ?? [status, 'bg-slate-100 text-slate-700 ring-slate-200']
  return <span className={'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset ' + colors}>
    <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />{label}
  </span>
}

export function EmptyState({ title, children, action }) {
  return <div className="rounded-xl border border-dashed border-slate-300 px-5 py-8 text-center">
    <FolderClosed className="mx-auto size-5 text-teal-700" aria-hidden="true" />
    <p className="mt-3 font-semibold text-slate-900">{title}</p>
    {children && <p className="mt-1 text-sm text-slate-600">{children}</p>}
    {action && <div className="mt-4">{action}</div>}
  </div>
}

export function ErrorState({ message, onRetry }) {
  return <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900">
    <p className="flex items-start gap-2" role="alert"><CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />{message}</p>
    {onRetry && <button className={secondaryClass} type="button" onClick={onRetry}>Try again</button>}
  </div>
}

export function StatCard({ label, value, icon: Icon }) {
  return <div className={panelClass + ' p-4 sm:p-5'}>
    <dt className="flex items-center gap-2 text-sm font-medium text-slate-600">
      <Icon className="size-4 shrink-0 text-teal-700" aria-hidden="true" />{label}
    </dt>
    <dd className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">{value}</dd>
  </div>
}

export function ProjectCard({ project }) {
  return <article className="flex min-w-0 flex-col justify-between rounded-xl border border-slate-200 bg-white shadow-xs">
    <div className="flex items-start gap-3 p-4 sm:p-5">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-teal-50 text-teal-700">
        <FolderClosed className="size-4" aria-hidden="true" />
      </span>
      <div className="min-w-0">
        <h3 className="break-words font-semibold text-slate-900">{project.name}</h3>
        {project.description && <p className="mt-1 line-clamp-2 break-words text-sm text-slate-600">{project.description}</p>}
        <p className="mt-2 text-sm text-slate-600">
          {project.repository_count} {project.repository_count === 1 ? 'repository' : 'repositories'} · {project.connected_repositories} connected
        </p>
      </div>
    </div>
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-3 text-sm sm:px-5">
      <p className="text-slate-600">{project.membership_role ?? 'Administrator'}</p>
      <Link className="inline-flex items-center gap-1 font-semibold text-teal-800 hover:underline" to={'/projects/' + project.id}>
        View project <ChevronRight className="size-4" aria-hidden="true" />
      </Link>
    </div>
  </article>
}

export function Modal({ open, title, children, onClose, drawer = false }) {
  const ref = useRef(null)
  const titleId = useId()
  useEffect(() => {
    const dialog = ref.current
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])
  return <dialog ref={ref} aria-labelledby={titleId} onClose={onClose}
    className={'backdrop:bg-slate-950/45 ' + (drawer
      ? 'm-0 h-dvh max-h-none w-[min(84vw,18rem)] max-w-none bg-[#101827] text-white lg:hidden'
      : 'm-auto w-[min(92vw,28rem)] rounded-2xl border border-slate-200 bg-white p-5 text-slate-900 shadow-xl sm:p-6')}>
    <div className={drawer ? 'sr-only' : 'flex items-center justify-between gap-3'}>
      <h2 id={titleId} className="text-lg font-semibold">{title}</h2>
      {!drawer && <button type="button" aria-label="Close dialog" onClick={onClose} className="rounded p-1 text-slate-600 hover:bg-slate-100">
        <X className="size-5" aria-hidden="true" />
      </button>}
    </div>
    {children}
  </dialog>
}

export function ConfirmDialog({ confirmation, onClose }) {
  return <Modal open={Boolean(confirmation)} title={confirmation?.title ?? 'Confirm action'} onClose={onClose}>
    {confirmation && <div className="mt-3 space-y-5">
      <p className="text-sm text-slate-600">{confirmation.message}</p>
      <div className="flex flex-wrap justify-end gap-2">
        <button className={secondaryClass} type="button" onClick={onClose}>Cancel</button>
        <button className={primaryClass} type="button" onClick={() => {
          onClose()
          confirmation.run()
        }}>{confirmation.action}</button>
      </div>
    </div>}
  </Modal>
}
