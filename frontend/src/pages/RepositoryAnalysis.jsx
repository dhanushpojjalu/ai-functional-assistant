import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { useAuth } from '../auth/AuthProvider.jsx'
import { panelClass, primaryClass, secondaryClass } from '../components/ProjectControls.jsx'
import { EmptyState, ErrorState, StatusBadge } from '../components/WorkspaceUI.jsx'
import { PageSkeleton } from '../components/Skeletons.jsx'

const PAGE_SIZE = 20
const POLL_MS = 3000
const stageLabels = {
  queued: 'Waiting for the worker', cloning: 'Validating and cloning branch', extracting: 'Reading and chunking source',
  embedding: 'Generating embeddings', completed: 'Analysis complete', failed: 'Analysis failed',
}

function Timestamp({ value }) {
  return <time dateTime={value}>{new Date(value).toLocaleString()}</time>
}

function JobCounts({ job }) {
  return <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
    {[
      ['Files discovered', job.files_discovered], ['Files processed', job.files_processed],
      ['Chunks', job.chunks_generated], ['Embeddings', job.embeddings_generated],
    ].map(([label, count]) => <div key={label} className="rounded-lg bg-slate-50 px-3 py-2">
      <dt className="text-slate-600">{label}</dt><dd className="font-semibold tabular-nums">{count}</dd>
    </div>)}
  </dl>
}

function Commit({ value }) {
  return value ? <code className="break-all text-xs font-medium text-slate-700">{value}</code> : 'Awaiting commit'
}

function ActiveJob({ job }) {
  return <section className={panelClass + ' space-y-4'} aria-label="Current analysis">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-lg font-semibold">Current analysis</h2><StatusBadge status={job.status} />
    </div>
    <div>
      <p className="flex justify-between gap-3 text-sm text-slate-700" id="analysis-stage">
        <span>{stageLabels[job.stage]}</span><span>{job.progress}%</span>
      </p>
      <progress className="mt-2 block h-2 w-full accent-teal-700" max={100} value={job.progress} aria-labelledby="analysis-stage" />
    </div>
    <Commit value={job.commit_sha} />
    <JobCounts job={job} />
  </section>
}

function HistoryItem({ job, retry }) {
  return <li className="space-y-3 py-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="min-w-0">
        <p className="break-words text-sm font-medium">{job.branch} · <Timestamp value={job.finished_at ?? job.created_at} /></p>
        <Commit value={job.commit_sha} />
      </div>
      <StatusBadge status={job.status} />
    </div>
    {job.reused_analysis_id
      ? <p className="text-sm text-teal-800">Reused the existing snapshot for this commit.</p>
      : <JobCounts job={job} />}
    {job.error_message && <p className="text-sm text-rose-900">{job.error_message}</p>}
    {retry && <button className={secondaryClass} type="button" onClick={retry}>Retry</button>}
  </li>
}

function AnalysisPage({ repositoryId }) {
  const { protectedRequest } = useAuth()
  const [context, setContext] = useState(null)
  const [history, setHistory] = useState(null)
  const [active, setActive] = useState(null)
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const base = '/repositories/' + repositoryId
  const activeId = active?.id
  const refresh = () => { setError(''); setRevision((value) => value + 1) }
  const readHistory = useCallback((signal) => protectedRequest(
    base + '/analyses?limit=' + PAGE_SIZE + '&offset=' + offset, { signal },
  ), [base, offset, protectedRequest])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    async function load() {
      try {
        const repository = await protectedRequest(base, { signal })
        const [project, analysis] = await Promise.all([
          protectedRequest('/projects/' + repository.project_id, { signal }),
          readHistory(signal),
        ])
        if (signal.aborted) return
        setContext({ repository, project })
        setHistory(analysis)
        setActive(analysis.active)
      } catch (failure) {
        if (!signal.aborted) setError(failure.message)
      }
    }
    load()
    return () => controller.abort()
  }, [base, protectedRequest, readHistory, revision])

  useEffect(() => {
    if (!activeId) return
    const controller = new AbortController()
    const { signal } = controller
    let timer
    async function poll() {
      try {
        const job = await protectedRequest('/jobs/' + activeId, { signal })
        if (signal.aborted) return
        if (job.status === 'queued' || job.status === 'running') {
          setActive(job)
          timer = window.setTimeout(poll, POLL_MS)
        } else {
          const analysis = await readHistory(signal)
          if (signal.aborted) return
          setHistory(analysis)
          setActive(analysis.active)
        }
      } catch (failure) {
        if (!signal.aborted) setError(failure.message)
      }
    }
    timer = window.setTimeout(poll, POLL_MS)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [activeId, protectedRequest, readHistory, revision])

  async function queue(path) {
    setBusy(true)
    setError('')
    try {
      setActive(await protectedRequest(path, { method: 'POST' }))
      setOffset(0)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  const { repository, project } = context ?? {}
  const canManage = project?.permissions.includes('repositories_manage')
  const isPublic = repository?.connection_status === 'CONNECTED' && repository.visibility === 'PUBLIC'
  const latest = history?.latest_completed
  const previous = history?.items.filter((job) => job.id !== activeId)
  const canStart = canManage && isPublic && !busy && !active
  return <div className="space-y-5">
    <Link to={project ? '/projects/' + project.id : '/repositories'} className="inline-block text-sm font-semibold text-teal-800 hover:underline">
      {project ? 'Back to ' + project.name : 'Back to repositories'}
    </Link>
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="break-words text-3xl font-semibold tracking-tight">{repository?.name ?? 'Repository analysis'}</h1>
        {repository && <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-slate-600">
          <span>{repository.provider === 'GITHUB' ? 'GitHub' : 'GitLab'} · {repository.branch}</span>
          <StatusBadge status={repository.connection_status} />
        </div>}
      </div>
      {canManage && isPublic && <button className={primaryClass} type="button" disabled={!history || !canStart}
        onClick={() => queue(base + '/analyze')}>{latest ? 'Reanalyze repository' : 'Analyze repository'}</button>}
    </header>
    {error && <ErrorState message={error} onRetry={refresh} />}
    {!history && !error && <PageSkeleton page="analysis" heading={false} />}
    {canManage && !isPublic && <p className="text-sm text-slate-600">Connect and validate a public branch to start indexing.</p>}
    {active && <ActiveJob job={active} />}
    {latest && <section className={panelClass + ' space-y-2'}>
      <h2 className="text-lg font-semibold">Last successful analysis</h2>
      <p className="text-sm text-slate-700"><Timestamp value={latest.finished_at} /> · {latest.branch}</p>
      <Commit value={latest.commit_sha} />
      <JobCounts job={latest} />
    </section>}
    {history && <section className={panelClass + ' space-y-3'}>
      <h2 className="text-lg font-semibold">Analysis history</h2>
      {previous.length ? <ul className="divide-y divide-slate-100">
        {previous.map((job) => <HistoryItem key={job.id} job={job}
          retry={job.status === 'failed' && canStart ? () => queue('/jobs/' + job.id + '/retry') : null} />)}
      </ul> : <EmptyState title={active ? 'No previous analyses' : 'No analysis jobs yet'} />}
      {(offset > 0 || history.next_offset !== null) && <div className="flex gap-2">
        <button type="button" className={secondaryClass} disabled={!offset} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</button>
        <button type="button" className={secondaryClass} disabled={history.next_offset === null} onClick={() => setOffset(history.next_offset)}>Next</button>
      </div>}
    </section>}
  </div>
}

export default function RepositoryAnalysis() {
  const { repositoryId } = useParams()
  return <AnalysisPage key={repositoryId} repositoryId={repositoryId} />
}
