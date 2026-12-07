import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth/AuthProvider.jsx'
import { Field, inputClass, panelClass, primaryClass, secondaryClass } from '../components/ProjectControls.jsx'
import { ErrorState, Modal } from '../components/WorkspaceUI.jsx'
import { PageSkeleton } from '../components/Skeletons.jsx'
import { changePassword, profileApi } from '../services/profile.js'

const fields = [
  { key: 'name', label: 'Full name', maxLength: 100, autoComplete: 'name', required: true },
  { key: 'phone_number', label: 'Phone number', maxLength: 32, type: 'tel', autoComplete: 'tel' },
  { key: 'designation', label: 'Designation', maxLength: 100, autoComplete: 'organization-title' },
  { key: 'department', label: 'Department', maxLength: 100 },
]

const initialValues = data => Object.fromEntries(fields.map(({ key }) => [key, data[key] ?? '']))
const clean = value => value.trim().replace(/\s+/g, ' ')

function PasswordForm({ close }) {
  const { client, profile } = useAuth()
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [codeRequired, setCodeRequired] = useState(false)
  const [complete, setComplete] = useState(false)
  const pending = useRef(false)

  async function sendCode() {
    if (pending.current) return
    pending.current = true
    setBusy(true); setError('')
    try {
      const response = await client.auth.reauthenticate()
      if (response.error) setError('The verification code could not be sent. Try again later.')
      else setNote('Check your verified email for the code.')
    } catch {
      setError('The verification code could not be sent. Try again later.')
    } finally { pending.current = false; setBusy(false) }
  }

  async function submit(event) {
    event.preventDefault()
    if (pending.current) return
    const form = event.currentTarget
    const data = new FormData(form)
    const password = String(data.get('newPassword'))
    if (password.length < 8 || password !== data.get('confirmation')) {
      setError('Enter a new password of at least eight characters and confirm it.')
      return
    }
    pending.current = true
    setBusy(true); setError(''); setNote('')
    try {
      const failure = await changePassword(client, profile.id, {
        currentPassword: data.get('currentPassword'), password, nonce: data.get('nonce'),
      })
      if (!failure) {
        form.reset(); setComplete(true); setNote('Your password was updated.')
      } else if (failure.code === 'reauthentication_needed' || failure.code === 'reauthentication_not_valid') {
        setCodeRequired(true)
        setError('Verify with an email code to continue.')
      } else {
        setError(failure.code === 'weak_password' ? 'Choose a stronger password.' :
          failure.status === 429 ? 'Too many attempts. Wait and try again.' : 'Password change failed. Check your current password and try again.')
      }
    } catch {
      setError('Password change could not be completed. Check your session and try again.')
    } finally { pending.current = false; setBusy(false) }
  }

  return <Modal open title="Change password" onClose={close}>
    {note && <p className="my-3 text-sm text-teal-800" role="status">{note}</p>}
    {complete ? <button type="button" className={secondaryClass} onClick={close}>Done</button> :
      <form className="mt-4 space-y-3" onSubmit={submit}>
        {error && <ErrorState message={error} />}
        <Field label="Current password"><input className={inputClass} type="password" name="currentPassword" autoComplete="current-password" required /></Field>
        <Field label="New password"><input className={inputClass} type="password" name="newPassword" autoComplete="new-password" minLength={8} required /></Field>
        <Field label="Confirm new password"><input className={inputClass} type="password" name="confirmation" autoComplete="new-password" minLength={8} required /></Field>
        {codeRequired && <div className="space-y-2">
          <button type="button" className={secondaryClass} disabled={busy} onClick={sendCode}>Send email code</button>
          <Field label="Verification code"><input className={inputClass} name="nonce" autoComplete="one-time-code" required /></Field>
        </div>}
        <button type="submit" className={primaryClass} disabled={busy}>{busy ? 'Processing…' : 'Update password'}</button>
      </form>}
  </Modal>
}

export default function Profile() {
  const { protectedRequest, acceptProfile } = useAuth()
  const [params, setParams] = useSearchParams()
  const api = useMemo(() => profileApi(protectedRequest), [protectedRequest])
  const [data, setData] = useState(null)
  const [draft, setDraft] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const pending = useRef(null)

  useEffect(() => {
    const controller = new AbortController()
    api.get(controller.signal).then(result => {
      if (!controller.signal.aborted) {
        setData(result); setDraft(initialValues(result)); setError('')
      }
    }).catch(failure => { if (!controller.signal.aborted) setError(failure.message) })
    return () => { controller.abort(); pending.current?.abort() }
  }, [api, revision])

  const changes = data && draft ? Object.fromEntries(fields.flatMap(({ key }) => {
    const value = clean(draft[key]) || null
    return value !== data[key] ? [[key, value]] : []
  })) : {}
  const dirty = Object.keys(changes).length > 0
  const phone = draft?.phone_number.trim()
  const validPhone = !phone || (/^\+?[0-9][0-9 ().-]*$/.test(phone) && /^\d{6,15}$/.test(phone.replace(/\D/g, '')))
  useEffect(() => {
    if (!dirty) return
    const protect = event => { event.preventDefault(); event.returnValue = true }
    window.addEventListener('beforeunload', protect)
    return () => window.removeEventListener('beforeunload', protect)
  }, [dirty])

  async function save(event) {
    event.preventDefault()
    if (pending.current || !dirty || !validPhone || !clean(draft.name)) return
    const request = new AbortController()
    pending.current = request
    setBusy(true); setError(''); setNotice('')
    try {
      const result = await api.save(changes, request.signal)
      if (!request.signal.aborted) {
        setData(result); setDraft(initialValues(result)); acceptProfile(result)
        setNotice('Profile updated.')
      }
    } catch (failure) {
      if (!request.signal.aborted) setError(failure.message)
    } finally {
      pending.current = null
      if (!request.signal.aborted) setBusy(false)
    }
  }

  return <div className="space-y-5">
    <h1 className="text-3xl font-semibold tracking-tight">My Profile</h1>
    {error && <ErrorState message={error} onRetry={!data ? () => { setError(''); setRevision(n => n + 1) } : undefined} />}
    {!data && !error && <PageSkeleton page="profile" heading={false} />}
    {data && <>
      <div className={panelClass + ' flex min-w-0 items-center gap-4'}>
        <span aria-hidden="true" className="grid size-12 shrink-0 place-items-center rounded-full bg-teal-100 text-lg font-semibold text-teal-900">{[...data.name.trim()][0]?.toUpperCase()}</span>
        <div className="min-w-0"><h2 className="break-words text-xl font-semibold">{data.name}</h2><p className="break-all text-sm text-slate-600">{data.email}</p></div>
      </div>
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <form className={panelClass + ' space-y-4'} onSubmit={save}>
          <h2 className="text-lg font-semibold">Personal information</h2>
          <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2">
            {fields.map(({ key, label, ...props }) => <Field label={label} key={key}>
              <input {...props} className={inputClass} aria-invalid={key === 'phone_number' && !validPhone || undefined} value={draft[key]}
                onChange={e => { setDraft(old => ({ ...old, [key]: e.target.value })); setNotice('') }} />
            </Field>)}
          </fieldset>
          {!validPhone && <p className="text-sm text-rose-800">Enter 6 to 15 digits. International prefixes and common separators are accepted.</p>}
          {notice && <p role="status" className="text-sm text-teal-800">{notice}</p>}
          <div className="flex flex-wrap gap-2">
            <button type="submit" className={primaryClass} disabled={busy || !dirty || !validPhone || !clean(draft.name)}>{busy ? 'Saving…' : 'Save changes'}</button>
            <button type="button" className={secondaryClass} disabled={!dirty || busy} onClick={() => { setDraft(initialValues(data)); setError(''); setNotice('') }}>Cancel</button>
          </div>
        </form>
        <div className="space-y-5">
          <section className={panelClass}><h2 className="text-lg font-semibold">Account information</h2>
            <dl className="mt-3 space-y-3 text-sm">{[
              ['Role', data.role], ['Approval status', data.status], ['Email verification', data.email_verified ? 'Verified' : 'Unverified'],
              ['Account ID', data.id], ['Created', new Date(data.created_at).toLocaleDateString()],
            ].map(([label, value]) => <div key={label}><dt className="font-medium">{label}</dt><dd className="break-all text-slate-600">{value}</dd></div>)}</dl>
          </section>
          <section className={panelClass}><h2 className="text-lg font-semibold">Account security</h2>
            <button type="button" className={secondaryClass + ' mt-3'} onClick={() => setParams({ security: 'password' })}>Change password</button>
          </section>
        </div>
      </div>
      {params.get('security') === 'password' && <PasswordForm close={() => setParams({}, { replace: true })} />}
    </>}
  </div>
}
