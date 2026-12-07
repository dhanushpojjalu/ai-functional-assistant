import { useEffect, useState } from 'react'
import { Search } from 'lucide-react'

import { useAuth } from '../auth/AuthProvider.jsx'
import { Field, Feedback, inputClass, panelClass, secondaryClass } from '../components/ProjectControls.jsx'
import { ConfirmDialog, EmptyState, StatusBadge } from '../components/WorkspaceUI.jsx'
import { SkeletonTable } from '../components/Skeletons.jsx'

const roles = ['ADMIN', 'PM', 'BA', 'VIEWER']
const statuses = ['PENDING', 'APPROVED', 'REJECTED']
const pageSize = 25

function UserActions({ user, busy, onUpdate }) {
  const [role, setRole] = useState(user.role)
  return <div className="flex flex-wrap items-center gap-2">
    <select className={secondaryClass} aria-label={'New role for ' + user.name} value={role} disabled={busy}
      onChange={(event) => setRole(event.target.value)}>
      {roles.map((item) => <option key={item}>{item}</option>)}
    </select>
    <button className={secondaryClass} type="button" disabled={busy || role === user.role}
      onClick={() => onUpdate(user, 'role', { role })}>Save role</button>
    <button className={secondaryClass} type="button" disabled={busy || !user.email_verified || user.status === 'APPROVED'}
      onClick={() => onUpdate(user, 'approve')}>Approve</button>
    <button className={secondaryClass + ' text-rose-800'} type="button" disabled={busy || user.status === 'REJECTED'}
      onClick={() => onUpdate(user, 'reject')}>Reject</button>
  </div>
}

export default function AdminUsers() {
  const { profile, protectedRequest, refreshProfile } = useAuth()
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const [users, setUsers] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmation, setConfirmation] = useState(null)

  useEffect(() => {
    const controller = new AbortController()
    const delay = window.setTimeout(async () => {
      try {
        const results = await protectedRequest('/admin/users/search', {
          method: 'POST', body: { query, status: status || null, offset, limit: pageSize + 1 },
          signal: controller.signal,
        })
        if (!controller.signal.aborted) setUsers(results)
      } catch (failure) {
        if (!controller.signal.aborted) {
          if ([401, 403].includes(failure.status)) setUsers([])
          setError(failure.message)
        }
      }
    }, 250)
    return () => {
      window.clearTimeout(delay)
      controller.abort()
    }
  }, [protectedRequest, query, status, offset, revision])

  function resetResults() {
    setUsers(null)
    setError('')
    setNotice('')
  }

  async function update(user, action, body) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const changed = await protectedRequest('/admin/users/' + user.id + '/' + action, { method: 'PATCH', body })
      setNotice('User updated.')
      setRevision((version) => version + 1)
      if (changed.id === profile.id) refreshProfile()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  function confirm(user, action, body) {
    const copy = {
      role: ['Change account role', 'Set the account role for ' + user.name + ' to ' + body?.role + '?', 'Save role'],
      approve: ['Approve account', 'Approve access for ' + user.name + '?', 'Approve'],
      reject: ['Reject account', 'Reject access for ' + user.name + '?', 'Reject'],
    }[action]
    setConfirmation({ title: copy[0], message: copy[1], action: copy[2], run: () => update(user, action, body) })
  }

  return <div className="space-y-5">
    <section><h1 className="text-3xl font-semibold tracking-tight text-slate-950">User management</h1>
      <p className="mt-1.5 text-sm text-slate-600">Review registrations and manage account access.</p></section>
    <section className={panelClass + ' space-y-4'}>
      <div className="grid gap-3 sm:max-w-lg sm:grid-cols-[minmax(0,1fr)_9rem]">
        <Field label="Find a user">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-slate-500" aria-hidden="true" />
            <input type="search" placeholder="Search by name or email" className={inputClass + ' pl-9'} maxLength={160} value={query}
              onChange={(event) => { resetResults(); setOffset(0); setQuery(event.target.value) }} />
          </div>
        </Field>
        <Field label="Account status">
          <select className={inputClass} value={status} onChange={(event) => { resetResults(); setOffset(0); setStatus(event.target.value) }}>
            <option value="">All statuses</option>
            {statuses.map((item) => <option key={item} value={item}>{item[0] + item.slice(1).toLowerCase()}</option>)}
          </select>
        </Field>
      </div>
      <Feedback error={error} notice={notice} />
      {!users && !error && <div data-skeleton="users" role="status" aria-label="Loading user management"><SkeletonTable /></div>}
      {users?.length === 0 && !error && <EmptyState title="No matching users" />}
      {users?.length > 0 && <table className="block w-full text-left text-sm md:table">
        <thead className="hidden border-b border-slate-200 text-slate-600 md:table-header-group">
          <tr><th scope="col" className="py-3 pr-4">User</th><th scope="col" className="pr-4">Status</th>
            <th scope="col" className="pr-4">Role</th><th scope="col">Actions</th></tr>
        </thead>
        <tbody className="block divide-y divide-slate-200 md:table-row-group">
          {users.slice(0, pageSize).map((user) => <tr key={user.id} className="block space-y-2 py-3 md:table-row md:space-y-0">
            <td className="block break-all md:table-cell md:py-3 md:pr-4">
              <p className="font-semibold text-slate-950">{user.name}</p><p className="text-slate-600">{user.email}</p>
              {!user.email_verified && <p className="text-xs text-amber-800">Email confirmation pending</p>}
            </td>
            <td className="inline-block pr-3 md:table-cell"><StatusBadge status={user.status} /></td>
            <td className="inline-block pr-3 text-xs font-medium text-slate-600 md:table-cell">{user.role}</td>
            <td className="block md:table-cell"><UserActions key={user.role} user={user} busy={busy} onUpdate={confirm} /></td>
          </tr>)}
        </tbody>
      </table>}
      {users && (offset > 0 || users.length > pageSize) && <div className="flex justify-between gap-3">
        <button className={secondaryClass} type="button" disabled={busy || offset === 0} onClick={() => { resetResults(); setOffset(offset - pageSize) }}>Previous</button>
        <button className={secondaryClass} type="button" disabled={busy || users.length <= pageSize} onClick={() => { resetResults(); setOffset(offset + pageSize) }}>Next</button>
      </div>}
      <ConfirmDialog confirmation={confirmation} onClose={() => setConfirmation(null)} />
    </section>
  </div>
}
