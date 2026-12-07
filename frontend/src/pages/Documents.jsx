import { useEffect, useMemo, useRef, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthProvider.jsx'
import { Field, inputClass, panelClass, primaryClass, secondaryClass } from '../components/ProjectControls.jsx'
import { ConfirmDialog, ErrorState, Modal } from '../components/WorkspaceUI.jsx'
import { SourceCard } from '../components/SourceCard.jsx'
import { ScopePicker } from '../components/ScopePicker.jsx'
import { PageSkeleton, Skeleton, SkeletonList, SkeletonMessage } from '../components/Skeletons.jsx'
import { documentApi, documentTypes } from '../services/documents.js'

function Composer({ api, run, busy, saved }) {
  const [kind, kindSet] = useState('impact'), [fmt, formatSet] = useState('docx'), [title, titleSet] = useState('')
  const [focus, focusSet] = useState(''), [scope, scopeSet] = useState(null)
  const [choices, choicesSet] = useState([]), [id, idSet] = useState(''), [more, moreSet] = useState(false)
  const [partial, partialSet] = useState(false), [messages, messagesSet] = useState([]), [ids, idsSet] = useState([])
  const [moreMessages, moreMessagesSet] = useState(false), [error, errorSet] = useState(''), [loaded, loadedSet] = useState(false)
  const selectedSource = kind === 'impact' || kind === 'conversation'
  useEffect(() => {
    const c = new AbortController()
    loadedSet(false); choicesSet([]); idSet(''); scopeSet(null); partialSet(false); errorSet(''); moreSet(false)
    const load = selectedSource ? api.sources(kind, 0, c.signal) : api.repositories(c.signal)
    load.then(rows => {
      if (c.signal.aborted) return
      choicesSet(rows); if (selectedSource) idSet(rows[0]?.id ?? '')
      moreSet(selectedSource && rows.length === 30); loadedSet(true)
    }).catch(e => { if (!c.signal.aborted) errorSet(e.message) })
    return () => c.abort()
  }, [api, kind, selectedSource])
  useEffect(() => {
    const c = new AbortController()
    idsSet([]); messagesSet([]); moreMessagesSet(false)
    if (partial && id && kind === 'conversation') api.messages(id, 0, c.signal).then(rows => {
      if (!c.signal.aborted) { messagesSet(rows); moreMessagesSet(rows.length === 40) }
    }).catch(e => { if (!c.signal.aborted) errorSet(e.message) })
    return () => c.abort()
  }, [api, id, partial, kind])
  const unavailable = !loaded || !choices.length || (selectedSource ? !id : scope?.length === 0) || (partial && !ids.length)
  function submit(e) {
    e.preventDefault()
    const body = { kind, title: title.trim(), format: fmt }
    if (selectedSource) body[kind === 'impact' ? 'impact_id' : 'conversation_id'] = id
    else { body.repository_ids = scope; body.focus = focus.trim() || null }
    if (kind === 'conversation' && partial) body.message_ids = ids
    run('Generating document…', async signal => {
      const result = await api.create(body, signal)
      titleSet(''); focusSet(''); idsSet([])
      await saved(result, signal)
    })
  }
  return <form className={panelClass + ' space-y-4'} onSubmit={submit}><fieldset disabled={busy} className="space-y-4">
    <div className="grid gap-4 sm:grid-cols-2"><Field label="Document type"><select className={inputClass} value={kind} onChange={e => kindSet(e.target.value)}>
      {Object.entries(documentTypes).map(([k,v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
      <Field label="Export format"><select className={inputClass} value={fmt} onChange={e => formatSet(e.target.value)}>
        <option value="docx">Word (.docx)</option><option value="pdf">PDF</option></select></Field></div>
    <Field label="Document title"><input required maxLength={120} className={inputClass} value={title} onChange={e => titleSet(e.target.value)} /></Field>
    {selectedSource ? <Field label={kind === 'impact' ? 'Impact report' : 'Conversation'}><select className={inputClass} value={id} onChange={e => idSet(e.target.value)}>
      {!choices.length && <option>{loaded ? 'No available sources' : 'Loading sources…'}</option>}
      {choices.map(r => <option key={r.id} value={r.id}>{r.title}</option>)}</select></Field> :
      <>{loaded ? <ScopePicker repositories={choices} scope={scope} onChange={scopeSet} disabled={busy} /> :
        !error && <div role="status" aria-label="Loading analyzed repositories"><Skeleton className="h-9 w-full" /></div>}
        <Field label="Focus (optional)"><input maxLength={500} className={inputClass} value={focus} onChange={e => focusSet(e.target.value)} /></Field>
        {loaded && !choices.length && <p>No completed repository analyses available.</p>}</>}
    {more && <button type="button" className={secondaryClass} onClick={() => run('Loading sources…', async signal => {
      const rows = await api.sources(kind, choices.length, signal); choicesSet([...choices,...rows]); moreSet(rows.length === 30)
    })}>Older sources</button>}
    {kind === 'conversation' && id && <label className="block text-sm"><input type="checkbox" checked={partial} onChange={e => partialSet(e.target.checked)} /> Select individual messages</label>}
    {partial && <div className="max-h-56 overflow-y-auto">{messages.map(m => <label className="block py-1 text-sm" key={m.id}>
      <input type="checkbox" checked={ids.includes(m.id)} disabled={!ids.includes(m.id) && ids.length >= 60}
        onChange={e => idsSet(e.target.checked ? [...ids,m.id] : ids.filter(x => x !== m.id))} /> {m.role} · {m.content.slice(0,120)}</label>)}
      {moreMessages && <button type="button" className={secondaryClass} onClick={() => run('Loading messages…', async signal => {
        const rows = await api.messages(id,messages.length,signal); messagesSet([...rows,...messages]); moreMessagesSet(rows.length === 40)
      })}>Older messages</button>}</div>}
    {error && <ErrorState message={error} />}
    <button className={primaryClass} disabled={unavailable || !title.trim()}>Generate document</button>
  </fieldset></form>
}

function Workspace({ project, request }) {
  const api = useMemo(() => documentApi(request, project), [request, project])
  const [rows, rowsSet] = useState(null), [more, moreSet] = useState(false), [doc, docSet] = useState(null)
  const [busy, busySet] = useState(''), [error, errorSet] = useState(''), [dialog, dialogSet] = useState(''), [name,nameSet] = useState('')
  const pending = useRef(null)
  async function list(signal, offset=0) {
    const next = await api.history(offset,signal)
    if (!signal.aborted) { rowsSet(old => offset ? [...old,...next] : next); moreSet(next.length===30) }
  }
  useEffect(() => {
    const c = new AbortController()
    list(c.signal).catch(e => { if (!c.signal.aborted) errorSet(e.message) })
    return () => { c.abort(); pending.current?.abort() }
  }, [api])
  async function run(label, fn) {
    if (pending.current) return
    const c = new AbortController()
    pending.current = c; busySet(label); errorSet('')
    try { await fn(c.signal) } catch (e) {
      if (!c.signal.aborted) { errorSet(e.message); if ([401,403,404].includes(e.status)) { docSet(null); rowsSet([]) } }
    } finally { pending.current=null; if (!c.signal.aborted) busySet('') }
  }
  async function saved(value,signal) { docSet(value); await list(signal) }
  return <div className="space-y-5"><Composer api={api} busy={!!busy} run={run} saved={saved} />
    {busy && <div role="status" className="space-y-2"><p className="text-sm text-slate-600">{busy}</p>{!doc && <SkeletonMessage />}</div>}{error && <ErrorState message={error} />}
    <div className="grid items-start gap-5 xl:grid-cols-[17rem_minmax(0,1fr)]"><aside className={panelClass}><h2 className="font-semibold">My documents</h2>
      {!rows && !error && <div role="status" aria-label="Loading document history"><SkeletonList /></div>}
      {rows?.length === 0 && <p className="mt-2 text-sm">No accessible documents yet.</p>}
      {rows?.map(r => <button key={r.id} className="block w-full break-words p-2 text-left text-sm text-teal-800" disabled={!!busy}
        onClick={() => run('Loading preview…',async s=>docSet(await api.read(r.id,s)))}>{r.title}</button>)}
      {more && <button className={secondaryClass} disabled={!!busy} onClick={() => run('Loading history…',s=>list(s,rows.length))}>Older documents</button>}</aside>
      {doc && <article className={panelClass + ' min-w-0 space-y-4 [overflow-wrap:anywhere]'} aria-label="Document preview">
        <h2 className="text-xl font-semibold">{doc.title}</h2><p className="text-sm">{documentTypes[doc.kind]} · {doc.content.prepared_by}</p>
        <p className="text-sm font-semibold text-amber-800">Human review required</p>
        <fieldset disabled={!!busy} className="flex flex-wrap gap-2">{['docx','pdf'].map(f=><button key={f} className={secondaryClass}
          onClick={()=>run('Downloading…',s=>api.download(doc.id,f,s))}>Download {f==='docx'?'Word':'PDF'}</button>)}
          <button className={secondaryClass} onClick={()=>{nameSet(doc.title);dialogSet('rename')}}>Rename</button>
          <button className={secondaryClass} onClick={()=>dialogSet('delete')}>Delete</button></fieldset>
        {doc.content.sections.map((sec,i)=><details className="border-t py-2" key={i}><summary className="cursor-pointer font-medium">{sec.heading}</summary>
          {sec.paragraphs.map((v,k)=><p className="my-2 whitespace-pre-wrap text-sm" key={k}>{v}</p>)}
          <ul className="list-disc space-y-2 pl-5 text-sm">{sec.bullets.map((v,k)=><li key={k}>{v}</li>)}</ul>
          <ul className="mt-2 space-y-2">{sec.sources.map((source,k)=><SourceCard key={k} source={source} />)}</ul></details>)}
        <h3 className="font-semibold">Limitations</h3>{doc.content.limitations.map((v,i)=><p className="text-sm" key={i}>{v}</p>)}</article>}
    </div>
    <Modal open={dialog==='rename'} title="Rename document" onClose={()=>dialogSet('')}><form className="space-y-3" onSubmit={e=>{
      e.preventDefault(); dialogSet(''); run('Renaming…', async s=>saved(await api.rename(doc.id,name.trim(),s),s))
    }}><Field label="New title"><input className={inputClass} required maxLength={120} value={name} onChange={e=>nameSet(e.target.value)} /></Field><button disabled={!name.trim()} className={primaryClass}>Save title</button></form></Modal>
    <ConfirmDialog confirmation={dialog==='delete'?{title:'Delete document',message:'Permanently delete this saved document?',action:'Delete',
      run:()=>run('Deleting…',async s=>{await api.remove(doc.id,s);docSet(null);await list(s)})}:null} onClose={()=>dialogSet('')} /></div>
}

export default function Documents() {
  const { profile,protectedRequest }=useAuth()
  const [projects,setProjects]=useState(null),[id,setId]=useState(''),[error,setError]=useState('')
  useEffect(()=>{
    const c=new AbortController()
    protectedRequest('/projects',{signal:c.signal}).then(rows=>{if(!c.signal.aborted)setProjects(rows.filter(p=>p.permissions.includes('document_export')))})
      .catch(e=>{if(!c.signal.aborted)setError(e.message)})
    return ()=>c.abort()
  },[protectedRequest])
  if(profile.role==='VIEWER')return <Navigate to="/denied" replace />
  const project=projects?.find(p=>p.id===id)??projects?.[0]
  return <div className="space-y-5"><header className="flex flex-wrap items-end justify-between gap-3"><h1 className="text-3xl font-semibold">Documents</h1>
    {project && <Field label="Project"><select className={inputClass} value={project.id} onChange={e=>setId(e.target.value)}>{projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>}</header>
    {error && <ErrorState message={error} />}{!projects && !error && <PageSkeleton page="documents" heading={false} />}
    {projects && !project && <p>No projects available for document generation.</p>}
    {project && <Workspace key={project.id} project={project.id} request={protectedRequest} />}</div>
}
