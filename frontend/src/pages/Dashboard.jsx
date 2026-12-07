import { useCallback, useEffect, useState } from 'react'
import { CircleAlert, FolderClosed, GitBranch, ListChecks, Plus, Search, ScanLine } from 'lucide-react'
import { Link } from 'react-router-dom'

import { useAuth } from '../auth/AuthProvider.jsx'
import { inputClass, panelClass, primaryClass } from '../components/ProjectControls.jsx'
import { EmptyState, ErrorState, ProjectCard, StatCard, StatusBadge } from '../components/WorkspaceUI.jsx'
import { PageSkeleton } from '../components/Skeletons.jsx'

function useWorkspace() {
  const { profile, protectedRequest } = useAuth()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const retry = useCallback(() => {
    setError('')
    setRevision((number) => number + 1)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    protectedRequest('/workspace', { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setData(result)
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [protectedRequest, profile.id, profile.role, revision])
  return { data, error, retry, profile }
}

function NewProjectLink({ profile }) {
  if (!['ADMIN', 'PM'].includes(profile.role)) return null
  return <Link className={primaryClass + ' gap-2'} to="/projects/new"><Plus className="size-4" aria-hidden="true" />New project</Link>
}

function RepositoryRows({ items }) {
  return <ul className="divide-y divide-slate-100">
    {items.map((repository) => <li key={repository.id} className="flex flex-wrap items-center gap-3 py-3.5">
      <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-slate-100 text-teal-700"><GitBranch className="size-4" aria-hidden="true" /></span>
      <div className="min-w-0 flex-1">
        <a href={repository.url} target="_blank" rel="noreferrer" className="block break-words text-sm font-semibold text-slate-900 hover:text-teal-800 hover:underline">{repository.name}</a>
        <p className="mt-0.5 break-words text-xs text-slate-600">{repository.provider === 'GITHUB' ? 'GitHub' : 'GitLab'} · {repository.branch} · {repository.visibility ?? 'Visibility unverified'}</p>
      </div>
      <Link to={'/projects/' + repository.project_id}
        className="max-w-44 truncate text-sm font-medium text-teal-800 hover:underline">{repository.project_name}</Link>
      {repository.visibility && repository.visibility !== 'PUBLIC'
        ? <span className="text-xs text-amber-800">Unavailable in this MVP</span>
        : <StatusBadge status={repository.connection_status} />}
      <Link to={'/repositories/' + repository.id + '/analyses'}
        className="text-sm font-medium text-teal-800 hover:underline">Analysis</Link>
    </li>)}
  </ul>
}

export default function Dashboard() {
  const { data, error, retry, profile } = useWorkspace()
  const recent = data?.projects.toSorted((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 4)
  const repositories = data?.repositories.filter(({ connection_status }) => connection_status === 'CONNECTED').slice(0, 6)
  return <div className="space-y-7">
    <section className="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Welcome, {profile.name}</h1>
        <p className="mt-1.5 text-sm text-slate-600">View your projects and connected repositories.</p>
      </div>
      <NewProjectLink profile={profile} />
    </section>
    {error && <ErrorState message={error} onRetry={retry} />}
    {!data && !error && <PageSkeleton page="dashboard" heading={false} />}
    {data && <>
      <dl className="grid grid-cols-2 gap-3 lg:gap-4 xl:grid-cols-5">
        <StatCard label="Projects" value={data.projects.length} icon={FolderClosed} />
        <StatCard label="Connected repositories" value={data.connected_repositories} icon={GitBranch} />
        <StatCard label="Analyzed repositories" value={data.analyzed_repositories} icon={ScanLine} />
        <StatCard label="Active jobs" value={data.active_analysis_jobs} icon={ListChecks} />
        <StatCard label="Failed jobs" value={data.failed_analysis_jobs} icon={CircleAlert} />
      </dl>
      <section className="space-y-3">
        <div className="flex items-center justify-between gap-4"><h2 className="text-lg font-semibold">Your projects</h2>
          <Link to="/projects" className="text-sm font-semibold text-teal-800 hover:underline">View all</Link></div>
        {recent.length ? <div className="grid gap-4 lg:grid-cols-2">{recent.map((project) => <ProjectCard project={project} key={project.id} />)}</div>
          : <EmptyState title="No projects assigned" action={<NewProjectLink profile={profile} />} />}
      </section>
      <section className={panelClass}>
        <div className="flex items-center justify-between gap-4"><h2 className="text-lg font-semibold">Connected repositories</h2>
          <Link to="/repositories" className="text-sm font-semibold text-teal-800 hover:underline">View all</Link></div>
        {repositories.length ? <RepositoryRows items={repositories} />
          : <div className="mt-4"><EmptyState title="No connected repositories">Open a project to view or connect repositories.</EmptyState></div>}
      </section>
    </>}
  </div>
}

function SearchInput({ label, value, onChange }) {
  return <label className="relative block w-full max-w-sm">
    <span className="sr-only">{label}</span>
    <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-slate-500" aria-hidden="true" />
    <input type="search" className={inputClass + ' pl-9'} placeholder={label} value={value} onChange={(event) => onChange(event.target.value)} />
  </label>
}

export function ProjectsPage() {
  const { data, error, retry, profile } = useWorkspace()
  const [query, setQuery] = useState('')
  const search = query.trim().toLowerCase()
  const projects = data?.projects.filter(({ name, description }) => (name + ' ' + description).toLowerCase().includes(search))
  return <div className="space-y-5">
    <section className="flex flex-wrap items-center justify-between gap-3">
      <div><h1 className="text-3xl font-semibold tracking-tight">Projects</h1><p className="mt-1.5 text-sm text-slate-600">Browse projects available to your account.</p></div>
      <NewProjectLink profile={profile} />
    </section>
    {error && <ErrorState message={error} onRetry={retry} />}
    {!data && !error && <PageSkeleton page="projects" heading={false} />}
    {data && <>
      <SearchInput label="Search projects" value={query} onChange={setQuery} />
      {projects.length ? <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{projects.map((project) => <ProjectCard project={project} key={project.id} />)}</div>
        : <EmptyState title={search ? 'No matching projects' : 'No projects assigned'} />}
    </>}
  </div>
}

export function RepositoriesPage() {
  const { data, error, retry } = useWorkspace()
  const [query, setQuery] = useState('')
  const search = query.trim().toLowerCase()
  const items = data?.repositories.filter((repository) =>
    [repository.name, repository.project_name, repository.provider, repository.branch].some((value) => value.toLowerCase().includes(search))
  )
  return <div className="space-y-5">
    <section><h1 className="text-3xl font-semibold tracking-tight">Repositories</h1>
      <p className="mt-1.5 text-sm text-slate-600">View repository and branch status across your projects.</p></section>
    {error && <ErrorState message={error} onRetry={retry} />}
    {!data && !error && <PageSkeleton page="repositories" heading={false} />}
    {data && <section className={panelClass + ' space-y-3'}>
      <SearchInput label="Search repositories" value={query} onChange={setQuery} />
      {items.length ? <RepositoryRows items={items} /> : <EmptyState title={search ? 'No matching repositories' : 'No repositories registered'} />}
    </section>}
  </div>
}
