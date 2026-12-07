import { useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'

import { useAuth } from '../auth/AuthProvider.jsx'
import { authMessage } from '../services/auth.js'

const inputStyle = 'w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 focus:border-teal-600 focus:outline-teal-600'
const buttonStyle = 'rounded-lg bg-teal-700 px-4 py-2 font-semibold text-white hover:bg-teal-800 disabled:opacity-50'

export function MessageCard({ title, children }) {
  return (
    <section className="mx-auto mt-8 max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
      <h1 className="text-2xl font-semibold tracking-tight text-slate-950">{title}</h1>
      <div className="mt-3 space-y-3 text-sm leading-relaxed text-slate-600">{children}</div>
    </section>
  )
}

export function AuthForm({ register = false }) {
  const { client, session, startupError, sessionNotice } = useAuth()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmationSent, setConfirmationSent] = useState(false)

  async function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const email = String(form.get('email')).trim()
    const password = String(form.get('password'))
    const name = String(form.get('name') ?? '').trim()
    if (register && !name) {
      setError('Enter your name.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const result = register
        ? await client.auth.signUp({
            email, password,
            options: { data: { name }, emailRedirectTo: window.location.origin + '/auth/confirm' },
          })
        : await client.auth.signInWithPassword({ email, password })
      if (result.error) {
        setError(authMessage(result.error))
      } else if (register && !result.data.session) {
        setConfirmationSent(true)
      }
    } catch {
      setError('Authentication could not be reached. Try again.')
    } finally {
      setBusy(false)
    }
  }

  if (session) return <Navigate to="/" replace />
  if (confirmationSent) {
    return (
      <MessageCard title="Check your email">
        <p>Open the confirmation link in the same browser. Once your email is confirmed, sign in to check your approval status.</p>
        <Link className="font-semibold text-teal-700 underline" to="/login">Back to sign in</Link>
      </MessageCard>
    )
  }
  return (
    <MessageCard title={register ? 'Request access' : 'Sign in'}>
      <p>{register ? 'Verify your email and an administrator can approve your account.' : 'Use your registered email to open your workspace.'}</p>
      {sessionNotice && <p role="status" className="rounded-lg bg-amber-50 p-3 text-amber-900">{sessionNotice}</p>}
      {(error || startupError) && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-rose-800">{error || startupError}</p>}
      <form className="space-y-4 pt-2" onSubmit={submit}>
        {register && <label className="block font-medium">Name
          <input className={inputStyle} name="name" autoComplete="name" maxLength={100} required />
        </label>}
        <label className="block font-medium">Email
          <input className={inputStyle} name="email" type="email" autoComplete="email" maxLength={320} required />
        </label>
        <label className="block font-medium">Password
          <input className={inputStyle} name="password" type="password" autoComplete={register ? 'new-password' : 'current-password'} minLength={register ? 8 : undefined} required />
        </label>
        <button className={buttonStyle + ' w-full'} type="submit" disabled={!client || session === undefined || busy}>
          {busy ? 'Please wait...' : register ? 'Create account' : 'Sign in'}
        </button>
      </form>
      <p>{register ? 'Already registered? ' : 'Need access? '}
        <Link className="font-semibold text-teal-700 underline" to={register ? '/login' : '/register'}>
          {register ? 'Sign in' : 'Create an account'}
        </Link>
      </p>
    </MessageCard>
  )
}

export function ConfirmationPage() {
  const { session, startupError } = useAuth()
  const location = useLocation()
  if (session) return <Navigate to="/" replace />
  if (startupError) return <MessageCard title="Email confirmation"><p role="alert">{startupError}</p></MessageCard>
  if (session === undefined) return <MessageCard title="Checking your confirmation"><p role="status">Please wait.</p></MessageCard>
  const invalid = new URLSearchParams(location.search).has('error') || new URLSearchParams(location.hash.slice(1)).has('error')
  return (
    <MessageCard title="Email confirmation">
      <p>{invalid ? 'That confirmation link may have expired. Try signing in if you have already confirmed your email.' : 'Sign in with your confirmed email to check your account status.'}</p>
      <Link className="font-semibold text-teal-700 underline" to="/login" replace>Go to sign in</Link>
    </MessageCard>
  )
}

export function ApprovalPage({ denied = false }) {
  const { profile, refreshProfile } = useAuth()
  const rejected = profile.status === 'REJECTED'
  return (
    <MessageCard title={denied ? 'Access denied' : 'Approval pending'}>
      <p>{denied
        ? rejected ? 'An administrator rejected your access request.' : 'Your account does not have permission to open this page.'
        : 'An administrator needs to approve your account before you can open the workspace.'}</p>
      {profile.status === 'APPROVED'
        ? <Link className="font-semibold text-teal-700 underline" to="/">Return to dashboard</Link>
        : <button className={buttonStyle} type="button" onClick={refreshProfile}>Check account status</button>}
    </MessageCard>
  )
}
