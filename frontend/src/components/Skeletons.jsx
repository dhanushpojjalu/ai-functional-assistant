import { Component, Suspense } from 'react'
import { panelClass, secondaryClass } from './ProjectControls.jsx'

export function Skeleton({ className = '' }) {
  return <div aria-hidden="true" className={'rounded-md bg-slate-200 motion-safe:animate-pulse ' + className} />
}

export function SkeletonText({ wide = false }) {
  return <div className="space-y-2"><Skeleton className={'h-4 ' + (wide ? 'w-5/6' : 'w-40 max-w-full')} /><Skeleton className="h-3 w-3/5" /></div>
}

export function SkeletonAvatar() { return <Skeleton className="size-12 shrink-0 rounded-full" /> }

export function SkeletonCard({ children }) {
  return <div className={panelClass + ' space-y-4'}>{children || <SkeletonText wide />}</div>
}

export function SkeletonStatsCard() {
  return <SkeletonCard><Skeleton className="h-3 w-24 max-w-full" /><Skeleton className="h-7 w-12" /></SkeletonCard>
}

export function SkeletonList({ count = 3 }) {
  return <div className="divide-y divide-slate-100">{Array.from({ length: count }, (_, index) => (
    <div key={index} className="flex items-center gap-4 py-4"><Skeleton className="size-9 shrink-0" />
      <div className="min-w-0 flex-1"><SkeletonText /></div><Skeleton className="hidden h-6 w-20 sm:block" /></div>
  ))}</div>
}

export function SkeletonTable() {
  return <SkeletonCard><div className="grid grid-cols-3 gap-4"><Skeleton className="h-4" /><Skeleton className="h-4" /><Skeleton className="h-4" /></div><SkeletonList count={5} /></SkeletonCard>
}

export function SkeletonForm({ columns = true, count = 4 }) {
  return <SkeletonCard><div className={'grid gap-4 ' + (columns ? 'sm:grid-cols-2' : '')}>
    {Array.from({ length: count }, (_, index) => <div key={index} className="space-y-2"><Skeleton className="h-3 w-24" /><Skeleton className="h-10 w-full" /></div>)}
  </div><Skeleton className="h-10 w-28" /></SkeletonCard>
}

export function SkeletonMessage() {
  return <div className="min-w-0 space-y-3 rounded-xl border border-slate-200 bg-white p-4">
    <Skeleton className="h-4 w-24" /><Skeleton className="h-3 w-full" /><Skeleton className="h-3 w-5/6" /><Skeleton className="h-3 w-2/3" />
  </div>
}

const labels = {
  dashboard: 'dashboard', projects: 'projects', project: 'project', newProject: 'project form',
  repositories: 'repositories', analysis: 'repository analysis', assistant: 'AI Assistant',
  impact: 'Impact Analysis', documents: 'Documents', users: 'users', profile: 'profile',
}

const stats = count => <div className="grid grid-cols-2 gap-3 xl:grid-cols-5">
  {Array.from({ length: count }, (_, index) => <SkeletonStatsCard key={index} />)}
</div>

function Shapes({ page }) {
  switch (page) {
    case 'dashboard':
      return <>{stats(5)}<div className="grid gap-4 lg:grid-cols-2"><SkeletonCard /><SkeletonCard /></div><SkeletonCard><SkeletonList /></SkeletonCard></>
    case 'projects':
      return <><Skeleton className="h-10 w-full max-w-sm" /><div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3"><SkeletonCard /><SkeletonCard /><SkeletonCard /></div></>
    case 'project':
      return <><SkeletonCard /><div className="grid gap-4 lg:grid-cols-2"><SkeletonCard><SkeletonList /></SkeletonCard><SkeletonTable /></div></>
    case 'analysis':
      return <><SkeletonCard />{stats(4)}<SkeletonCard><SkeletonList /></SkeletonCard></>
    case 'repositories':
      return <SkeletonCard><Skeleton className="h-10 w-full max-w-sm" /><SkeletonList count={4} /></SkeletonCard>
    case 'assistant':
      return <><Skeleton className="h-10 w-full max-w-xs" /><div className="grid gap-4 xl:grid-cols-[15rem_minmax(0,1fr)]">
        <SkeletonCard><SkeletonList /></SkeletonCard><div className="space-y-3"><SkeletonMessage /><SkeletonMessage /><Skeleton className="h-16" /></div></div></>
    case 'impact':
    case 'documents':
      return <><SkeletonForm /><div className="grid gap-4 xl:grid-cols-[17rem_minmax(0,1fr)]"><SkeletonCard><SkeletonList /></SkeletonCard><SkeletonCard><SkeletonMessage /></SkeletonCard></div></>
    case 'users':
      return <><div className="flex flex-wrap gap-3"><Skeleton className="h-10 w-60" /><Skeleton className="h-10 w-32" /></div><SkeletonTable /></>
    case 'profile':
      return <><SkeletonCard><div className="flex items-center gap-4"><SkeletonAvatar /><div className="flex-1"><SkeletonText /></div></div></SkeletonCard>
        <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]"><SkeletonForm /><SkeletonCard><SkeletonList count={4} /></SkeletonCard></div></>
    default:
      return <SkeletonForm columns={false} count={2} />
  }
}

export function PageSkeleton({ page, heading = true }) {
  return <div role="status" aria-label={'Loading ' + (labels[page] || 'workspace')} className="space-y-5" data-skeleton={page}>
    <div aria-hidden="true" className="space-y-5">{heading && <><Skeleton className="h-8 w-48" /><Skeleton className="h-4 w-72 max-w-full" /></>}
      <Shapes page={page} />
    </div>
  </div>
}

class RouteError extends Component {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  render() {
    if (this.state.failed) return <div className={panelClass + ' space-y-3'} role="alert">
      <p>This page could not be loaded.</p>
      <button className={secondaryClass} onClick={() => window.location.reload()} type="button">Reload page</button>
    </div>
    return this.props.children
  }
}

export function RouteFallback({ page, children }) {
  return <RouteError key={page}><Suspense fallback={<PageSkeleton page={page} />}>{children}</Suspense></RouteError>
}
