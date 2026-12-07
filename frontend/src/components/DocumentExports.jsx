import { useEffect, useRef, useState } from 'react'
import { secondaryClass } from './ProjectControls.jsx'
import { documentApi } from '../services/documents.js'

export default function DocumentExports({ project, request, kind, source }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState('')
  const pending = useRef(null)
  useEffect(() => () => pending.current?.abort(), [])
  async function exportFile(format) {
    if (pending.current) return
    const c = new AbortController()
    pending.current = c
    setBusy(true); setNotice('Preparing export…')
    try {
      const api = documentApi(request, project)
      const saved = await api.create({ kind, title: source.title, format, [kind === 'impact' ? 'impact_id' : 'conversation_id']: source.id }, c.signal)
      await api.download(saved.id, format, c.signal)
      if (!c.signal.aborted) setNotice('Saved to Documents. Download started.')
    } catch (e) { if (!c.signal.aborted) setNotice(e.message) }
    finally { pending.current = null; if (!c.signal.aborted) setBusy(false) }
  }
  return <div className="flex flex-wrap items-center gap-2">
    {['docx', 'pdf'].map(f => <button className={secondaryClass} key={f} type="button" disabled={busy} onClick={() => exportFile(f)}>
      Export {f === 'docx' ? 'Word' : 'PDF'}</button>)}<span role="status" className="text-sm">{notice}</span>
  </div>
}
