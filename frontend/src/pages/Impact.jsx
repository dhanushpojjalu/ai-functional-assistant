import { useEffect, useMemo, useRef, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthProvider.jsx'
import { SourceCard, copyResponse } from '../components/SourceCard.jsx'
import { Field, inputClass, panelClass, primaryClass, secondaryClass } from '../components/ProjectControls.jsx'
import { ConfirmDialog, ErrorState, Modal } from '../components/WorkspaceUI.jsx'
import { impactApi } from '../services/impact.js'
import { ScopePicker } from '../components/ScopePicker.jsx'
import { PageSkeleton, Skeleton, SkeletonList, SkeletonMessage } from '../components/Skeletons.jsx'
import DocumentExports from '../components/DocumentExports.jsx'

const order = ['Requirement summary', 'Existing functionality', 'Potentially impacted modules', 'Potentially impacted files',
  'API impact', 'Database and data models', 'Business rules', 'Dependencies and integrations', 'Implementation considerations',
  'Regression risks', 'Recommended tests', 'Assumptions and limitations']
const colors = { HIGH: 'bg-rose-100 text-rose-900', MEDIUM: 'bg-amber-100 text-amber-900', LOW: 'bg-slate-100 text-slate-700' }

function Result({ report, copy }) {
  const { sources, sections } = report.result
  return <article className="min-w-0 space-y-4" aria-label="Impact report">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0"><h2 className="break-words text-xl font-semibold">{report.title}</h2>
        <p className="text-sm text-amber-800">{report.status === 'insufficient' ? 'Insufficient source evidence · ' : ''}Human review required</p></div>
      <button className={secondaryClass} onClick={copy}>Copy report</button>
    </div>
    {order.map(name => <section key={name} className={panelClass}><h3 className="font-semibold">{name}</h3>
      <ul className="mt-2 divide-y divide-slate-100">{sections[name].map((f, i) => <li key={i} className="min-w-0 space-y-1 py-2 text-sm">
        <div className="flex flex-wrap items-center gap-2"><span className="font-semibold capitalize text-teal-800">{f.kind}</span>
          {f.priority && <span className={'rounded px-2 py-0.5 text-xs ' + colors[f.priority]}>{f.priority} review priority</span>}</div>
        <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{f.text}</p>
        {f.reason && <p className="text-slate-600">{f.reason}</p>}
        {f.refs.map(id => <a key={id} className="mr-3 text-teal-800 underline" href={'#impact-source-' + id}>Source {id}</a>)}
      </li>)}</ul></section>)}
    <section className={panelClass}><h3 className="font-semibold">Verified source references</h3>
      {!sources.length && <p className="mt-2 text-sm">No supported references.</p>}
      {sources.map(s => <ul key={s.evidence_id} id={'impact-source-' + s.evidence_id} className="mt-2"><SourceCard source={s} /></ul>)}</section>
  </article>
}

function Workspace({ project, request, canExport }) {
  const api = useMemo(() => impactApi(request, project), [request, project])
  const [repos, setRepos] = useState(null), [scope, setScope] = useState(null)
  const [title, setTitle] = useState(''), [requirement, setRequirement] = useState('')
  const [history, setHistory] = useState(null), [more, setMore] = useState(false), [report, setReport] = useState(null)
  const [busy, setBusy] = useState(''), [error, setError] = useState(''), [notice, setNotice] = useState('')
  const [dialog, setDialog] = useState(''), [newTitle, setNewTitle] = useState('')
  const pending = useRef(null), attempt = useRef(null)
  async function load(signal, offset = 0) {
    const rows = await api.history(offset, signal)
    if (signal.aborted) return
    setHistory(old => offset ? [...old, ...rows] : rows)
    setMore(rows.length === 30)
  }
  useEffect(() => {
    const c = new AbortController()
    Promise.all([api.repositories(c.signal), load(c.signal)]).then(([rows]) => {
      if (!c.signal.aborted) setRepos(rows)
    }).catch(e => { if (!c.signal.aborted) setError(e.message) })
    return () => { c.abort(); pending.current?.abort() }
  }, [api])
  async function run(label, fn) {
    if (pending.current) return
    const c = new AbortController()
    pending.current = c
    setBusy(label); setNotice(''); setError('')
    try { await fn(c.signal) } catch (e) {
      if (!c.signal.aborted) { setError(e.message); if ([401, 403, 404].includes(e.status)) { setReport(null); setHistory([]) } }
    } finally { pending.current = null; if (!c.signal.aborted) setBusy('') }
  }
  function generate(e) {
    e.preventDefault()
    const payload = { title: title.trim() || null, requirement: requirement.trim(), repository_ids: scope }
    const key = JSON.stringify(payload)
    if (attempt.current?.key !== key) attempt.current = { key, id: api.requestId() }
    run('Analyzing selected snapshots…', async signal => {
      const saved = await api.generate({ ...payload, request_id: attempt.current.id }, signal)
      setReport(saved); setTitle(''); setRequirement(''); attempt.current = null; await load(signal)
    })
  }
  function manage(action) {
    setDialog('')
    run('Updating report…', async signal => {
      if (action === 'rename') setReport(await api.rename(report.id, newTitle.trim(), signal))
      else { await api.remove(report.id, signal); setReport(null) }
      await load(signal)
    })
  }
  async function copy() {
    const lines = [report.title, 'Human review required', ...order.flatMap(name =>
      [name, ...report.result.sections[name].map(f => [f.kind, f.text, f.priority, f.reason, f.refs.map(id => '[' + id + ']').join(' ')].filter(Boolean).join(' · '))]),
      ...report.result.sources.map(s => '[' + s.evidence_id + '] ' + s.url)]
    try { await copyResponse(lines.join('\n')); setNotice('Report copied') } catch { setError('Copy unavailable in this browser.') }
  }
  return <div className="space-y-5">
    <form className={panelClass + ' space-y-4'} onSubmit={generate}>
      <Field label="Report title (optional)"><input className={inputClass} maxLength={120} value={title} onChange={e => setTitle(e.target.value)} /></Field>
      {repos && <ScopePicker repositories={repos} scope={scope} onChange={setScope} disabled={!!busy} />}
      {!repos && !error && <div role="status" aria-label="Loading analyzed repositories"><Skeleton className="h-9 w-full" /></div>}
      {repos?.length === 0 && <p>Analyze a connected repository to generate a report.</p>}
      <Field label="Enhancement requirement"><textarea className={inputClass} required minLength={8} maxLength={1600} rows={4} value={requirement}
        onChange={e => setRequirement(e.target.value)} /></Field>
      <button className={primaryClass} disabled={!!busy || !repos?.length || scope?.length === 0 || requirement.trim().length < 8}>Analyze Impact</button>
    </form>
    {busy && <div role="status" className="space-y-2"><p className="text-sm text-slate-600">{busy}</p>{!report && <SkeletonMessage />}</div>}{error && <ErrorState message={error} />}{notice && <p role="status">{notice}</p>}
    <div className="grid items-start gap-5 xl:grid-cols-[17rem_minmax(0,1fr)]">
      <aside className={panelClass}><h2 className="font-semibold">My reports</h2>
        {!history && !error && <div role="status" aria-label="Loading report history"><SkeletonList /></div>}
        {history?.length === 0 && <p className="mt-2 text-sm">No accessible reports yet.</p>}
        {history?.map(r => <button key={r.id} className="mt-2 block w-full break-words rounded-lg bg-slate-50 p-2 text-left text-sm text-teal-900"
          disabled={!!busy} onClick={() => run('Loading report…', async s => setReport(await api.read(r.id, s)))}>{r.title}</button>)}
        {more && <button className={secondaryClass} disabled={!!busy} onClick={() => run('Loading history…', s => load(s, history.length))}>Older reports</button>}
      </aside>
      {report && <div className="min-w-0 space-y-3"><div className="flex gap-2">
        <button className={secondaryClass} disabled={!!busy} onClick={() => { setNewTitle(report.title); setDialog('rename') }}>Rename</button>
        <button className={secondaryClass} disabled={!!busy} onClick={() => setDialog('delete')}>Delete</button></div>
        {canExport && <DocumentExports key={report.id} project={project} request={request} kind="impact" source={report} />}
        <Result report={report} copy={copy} /></div>}
    </div>
    <Modal open={dialog === 'rename'} title="Rename report" onClose={() => setDialog('')}>
      <form className="space-y-3" onSubmit={e => { e.preventDefault(); manage('rename') }}><Field label="New title">
        <input required maxLength={120} className={inputClass} value={newTitle} onChange={e => setNewTitle(e.target.value)} /></Field>
        <button className={primaryClass} disabled={!newTitle.trim()}>Save title</button></form>
    </Modal>
    <ConfirmDialog confirmation={dialog === 'delete' ? { title: 'Delete report', message: 'Permanently delete this private impact report?', action: 'Delete', run: () => manage('delete') } : null} onClose={() => setDialog('')} />
  </div>
}

export default function Impact() {
  const { profile, protectedRequest } = useAuth()
  const [projects, setProjects] = useState(null), [selection, select] = useState(''), [error, setError] = useState('')
  useEffect(() => {
    const c = new AbortController()
    protectedRequest('/projects', { signal: c.signal }).then(rows => {
      if (!c.signal.aborted) setProjects(rows.filter(p => p.permissions.includes('impact_run')))
    }).catch(e => { if (!c.signal.aborted) setError(e.message) })
    return () => c.abort()
  }, [protectedRequest])
  if (profile.role === 'VIEWER') return <Navigate to="/denied" replace />
  const project = projects?.find(p => p.id === selection) ?? projects?.[0]
  return <div className="space-y-5"><header className="flex flex-wrap items-end justify-between gap-3">
    <h1 className="text-3xl font-semibold tracking-tight">Impact Analysis</h1>
    {project && <Field label="Project"><select className={inputClass} value={project.id} onChange={e => select(e.target.value)}>
      {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>}</header>
    {error && <ErrorState message={error} />}{!projects && !error && <PageSkeleton page="impact" heading={false} />}
    {projects && !project && <p>No projects available for impact analysis.</p>}
    {project && <Workspace key={project.id} project={project.id} request={protectedRequest} canExport={project.permissions.includes('document_export')} />}</div>
}
