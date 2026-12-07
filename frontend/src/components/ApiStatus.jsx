import { useEffect, useState } from 'react'
import { checkApiHealth } from '../services/api.js'

const labels = {
  checking: 'Checking connection…',
  online: 'Connected',
  offline: 'Unavailable',
}

export default function ApiStatus() {
  const [status, setStatus] = useState('checking')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    checkApiHealth(controller.signal)
      .then(() => setStatus('online'))
      .catch(() => {
        if (!controller.signal.aborted) setStatus('offline')
      })
    return () => controller.abort()
  }, [attempt])

  function retry() {
    setStatus('checking')
    setAttempt((previous) => previous + 1)
  }

  return (
    <section aria-labelledby="api-heading" className="rounded-xl border border-slate-200 bg-white p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 id="api-heading" className="font-semibold">Backend API</h2>
          <p role="status" className="mt-1 text-sm text-slate-600">{labels[status]}</p>
        </div>
        <button
          type="button"
          disabled={status === 'checking'}
          onClick={retry}
          className="rounded-md border border-slate-300 px-3 py-2 text-sm font-medium hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-teal-400 disabled:opacity-50"
        >
          Recheck API
        </button>
      </div>
    </section>
  )
}
