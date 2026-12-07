import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'

import { useAuth } from '../auth/AuthProvider.jsx'
import {
  Feedback, Field, ProjectFields, formValues, inputClass, panelClass, primaryClass, secondaryClass,
} from '../components/ProjectControls.jsx'
import SearchableSelect from '../components/SearchableSelect.jsx'
import { PageSkeleton } from '../components/Skeletons.jsx'
import { ConfirmDialog, StatusBadge } from '../components/WorkspaceUI.jsx'

const membershipRoles = ['PM', 'BA', 'VIEWER']

function Roles({ initial = 'VIEWER' }) {
  return <select name="role" defaultValue={initial} className={inputClass}>
    {membershipRoles.map((role) => <option key={role}>{role}</option>)}
  </select>
}

export function NewProject() {
  const { profile, protectedRequest } = useAuth()
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)

  async function submit(event) {
    const body = formValues(event)
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    try {
      const project = await protectedRequest('/projects', { method: 'POST', body })
      navigate('/projects/' + project.id, { replace: true })
    } catch (failure) {
      setError(failure.message)
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  if (!['ADMIN', 'PM'].includes(profile.role)) return <Navigate to="/denied" replace />
  return <section className={panelClass + ' mx-auto max-w-xl space-y-4'}>
    <h1 className="text-2xl font-semibold">New project</h1>
    <Feedback error={error} />
    <form className="space-y-4" onSubmit={submit}>
      <ProjectFields />
      <div className="flex gap-3">
        <button className={primaryClass} disabled={busy}>{busy ? 'Creating...' : 'Create project'}</button>
        <Link className={secondaryClass} to="/projects">Cancel</Link>
      </div>
    </form>
  </section>
}

function MemberSection({ projectId, members, busy, action }) {
  const { profile, protectedRequest } = useAuth()
  const [selected, setSelected] = useState(null)
  const [selectorVersion, setSelectorVersion] = useState(0)
  const [confirmation, setConfirmation] = useState(null)
  const base = '/projects/' + projectId + '/members'
  const search = useCallback((query, offset, signal) => protectedRequest(
    '/projects/' + projectId + '/eligible-users/search', {
      method: 'POST', body: { query, offset, limit: 12 }, signal,
    },
  ), [projectId, protectedRequest])
  const canAssign = selected && !members.some((member) => member.user_id === selected.id)

  async function assign(event) {
    const body = formValues(event)
    const form = event.currentTarget
    if (!canAssign) return
    const ok = await action(base, { method: 'POST', body: { ...body, user_id: selected.id } }, 'Member added.')
    if (ok) {
      form.reset()
      setSelected(null)
      setSelectorVersion((version) => version + 1)
    }
  }

  return <section className={panelClass + ' space-y-4'}>
    <h2 className="text-xl font-semibold">Members</h2>
    <form className="grid items-start gap-3 sm:grid-cols-[minmax(0,1fr)_8rem_auto]" onSubmit={assign}>
      <SearchableSelect key={selectorVersion} label="Registered user" placeholder={profile.role === 'ADMIN' ? 'Search by name or email' : 'Search by name'}
        value={selected} onChange={setSelected} search={search} disabled={busy} />
      <Field label="Project role"><Roles /></Field>
      <button className={primaryClass + ' sm:mt-6'} disabled={busy || !canAssign}>Add member</button>
    </form>
    <ConfirmDialog confirmation={confirmation} onClose={() => setConfirmation(null)} />
    {members.length === 0 && <p className="text-sm text-slate-600">No members have been assigned.</p>}
    <ul className="divide-y divide-slate-200">
      {members.map((member) => <li className="flex flex-wrap items-center justify-between gap-3 py-3" key={member.user_id}>
        <div><p className="font-medium">{member.name}</p>
          <p className="text-sm text-slate-600">{member.role}{member.active ? '' : ' · Access inactive'}</p></div>
        <div className="flex flex-wrap items-end gap-2">
          {membershipRoles.includes(member.role) && <form key={member.role} className="flex items-end gap-2" onSubmit={(event) =>
            action(base + '/' + member.user_id, { method: 'PATCH', body: formValues(event) }, 'Member role updated.')
          }>
            <Field label="Change role"><Roles initial={member.role} /></Field>
            <button className={secondaryClass} disabled={busy || !member.active}>Save role</button>
          </form>}
          <button className={secondaryClass} type="button" disabled={busy} onClick={() => {
            setConfirmation({
              title: 'Remove project member',
              message: member.name + ' will lose access granted by this membership.',
              action: 'Remove member',
              run: () => action(base + '/' + member.user_id, { method: 'DELETE' }, 'Member removed.'),
            })
          }}>Remove</button>
        </div>
      </li>)}
    </ul>
  </section>
}

function RepositoryForm({ initial, busy, onSubmit, onCancel }) {
  return <form className="grid items-end gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2" onSubmit={onSubmit}>
    <Field label="Provider">
      <select name="provider" defaultValue={initial?.provider ?? 'GITHUB'} className={inputClass}>
        <option value="GITHUB">GitHub</option><option value="GITLAB">GitLab</option>
      </select>
    </Field>
    <Field label="Branch">
      <input name="branch" defaultValue={initial?.branch ?? 'main'} className={inputClass} required maxLength={255} />
    </Field>
    <div className="sm:col-span-2">
      <Field label="Repository HTTPS URL">
        <input type="url" name="url" defaultValue={initial?.url} placeholder="https://github.com/owner/repository"
          className={inputClass} required maxLength={600} />
      </Field>
    </div>
    <div className="flex flex-wrap gap-2 sm:col-span-2">
      <button className={primaryClass} disabled={busy}>{busy ? 'Working...' : initial ? 'Save repository' : 'Connect and validate'}</button>
      {onCancel && <button className={secondaryClass} type="button" onClick={onCancel} disabled={busy}>Cancel</button>}
    </div>
  </form>
}

function RepositorySection({ project, items, busy, action }) {
  const [editing, setEditing] = useState(null)
  const [confirmation, setConfirmation] = useState(null)
  const canManage = project.permissions.includes('repositories_manage')
  return <section className={panelClass + ' space-y-4'}>
    <h2 className="text-xl font-semibold">Repositories</h2>
    {canManage && <p className="text-sm text-slate-600">Connect a public GitHub or GitLab repository.</p>}
    <ConfirmDialog confirmation={confirmation} onClose={() => setConfirmation(null)} />
    {canManage && <RepositoryForm busy={busy} onSubmit={(event) => {
      const body = formValues(event)
      const form = event.currentTarget
      action('/projects/' + project.id + '/repositories', { method: 'POST', body }, 'Repository connected.')
        .then((ok) => { if (ok) form.reset() })
    }} />}
    {items.length === 0 && <p className="text-sm text-slate-600">No repositories have been registered.</p>}
    <ul className="divide-y divide-slate-200">
      {items.map((item) => {
        const base = '/repositories/' + item.id
        return <li key={item.id} className="space-y-3 py-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 space-y-1">
              <p className="break-words font-semibold">{item.name}</p>
              <a className="break-all text-sm text-teal-800 hover:underline" href={item.url} target="_blank" rel="noreferrer">{item.url}</a>
              <p className="text-sm text-slate-600">{item.provider} · {item.branch} · {item.visibility ?? 'Visibility unverified'}</p>
              {item.visibility && item.visibility !== 'PUBLIC' && <p className="text-sm text-amber-800">Unavailable in this MVP</p>}
              {item.default_branch && item.default_branch !== item.branch && <p className="text-sm text-slate-600">Default branch: {item.default_branch}</p>}
              {item.validation_error && <p className="text-sm text-rose-900">{item.validation_error}</p>}
            </div>
            <div className="flex items-center gap-2">
              <StatusBadge status={item.connection_status} />
              <Link to={base + '/analyses'} className={secondaryClass}>Analysis</Link>
            </div>
          </div>
          {canManage && <div className="flex flex-wrap gap-2">
            <button className={secondaryClass} type="button" disabled={busy} onClick={() => setEditing(item.id)}>Edit</button>
            <button className={secondaryClass} type="button" disabled={busy}
              onClick={() => action(base + '/validate', { method: 'POST' }, 'Repository validated.')}>Validate branch</button>
            <button className={secondaryClass} type="button" disabled={busy} onClick={() => {
              setConfirmation({
                title: 'Disconnect repository',
                message: item.name + ' will be removed from the project list. Its analysis history is retained.',
                action: 'Disconnect',
                run: () => action(base, { method: 'DELETE' }, 'Repository disconnected.'),
              })
            }}>Disconnect</button>
          </div>}
          {canManage && editing === item.id && <RepositoryForm initial={item} busy={busy} onCancel={() => setEditing(null)} onSubmit={(event) =>
            action(base, { method: 'PATCH', body: formValues(event) }, 'Repository updated. Validate its branch to reconnect.')
              .then((ok) => { if (ok) setEditing(null) })
          } />}
        </li>
      })}
    </ul>
  </section>
}

function ProjectDetail({ id }) {
  const { protectedRequest } = useAuth()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState(0)
  const [editing, setEditing] = useState(false)
  const pending = useRef(false)
  const base = '/projects/' + id

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    async function load() {
      try {
        const project = await protectedRequest(base, options)
        const [repositories, members] = await Promise.all([
          protectedRequest(base + '/repositories', options),
          project.permissions.includes('members_manage') ? protectedRequest(base + '/members', options) : [],
        ])
        if (!controller.signal.aborted) setData({ project, repositories, members })
      } catch (failure) {
        if (!controller.signal.aborted) {
          if ([401, 403, 404].includes(failure.status)) setData(null)
          setError(failure.message)
        }
      }
    }
    load()
    return () => controller.abort()
  }, [base, protectedRequest, version])

  async function action(path, options, success) {
    if (pending.current) return false
    pending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await protectedRequest(path, options)
      if (result?.validation_error) setError(result.validation_error)
      else setNotice(success)
      setVersion((previous) => previous + 1)
      return !result?.validation_error
    } catch (failure) {
      setError(failure.message)
      return false
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  return <div className="space-y-5">
    <Link to="/projects" className="text-sm font-semibold text-teal-800 hover:underline">Back to projects</Link>
    <Feedback error={error} notice={notice} />
    {!data && !error && <PageSkeleton page="project" />}
    {data && <>
      <section className={panelClass + ' space-y-4'}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h1 className="break-words text-3xl font-semibold tracking-tight">{data.project.name}</h1>
            {data.project.description && <p className="mt-2 whitespace-pre-line break-words text-slate-600">{data.project.description}</p>}
            <p className="mt-2 text-sm text-slate-600">{data.project.membership_role ?? 'Administrator'} · {data.project.connected_repositories} connected</p>
          </div>
          {data.project.permissions.includes('project_manage') && !editing && <button className={secondaryClass} type="button" onClick={() => setEditing(true)}>Edit project</button>}
        </div>
        {editing && data.project.permissions.includes('project_manage') && <form className="space-y-3" onSubmit={(event) =>
          action(base, { method: 'PATCH', body: formValues(event) }, 'Project updated.').then((ok) => { if (ok) setEditing(false) })
        }>
          <ProjectFields project={data.project} />
          <div className="flex gap-2"><button className={primaryClass} disabled={busy}>Save changes</button>
            <button className={secondaryClass} type="button" onClick={() => setEditing(false)}>Cancel</button></div>
        </form>}
      </section>
      <RepositorySection project={data.project} items={data.repositories} busy={busy} action={action} />
      {data.project.permissions.includes('members_manage') && (
        <MemberSection projectId={id} members={data.members} busy={busy} action={action} />
      )}
    </>}
  </div>
}

export function ProjectDetails() {
  const { projectId } = useParams()
  return <ProjectDetail key={projectId} id={projectId} />
}
