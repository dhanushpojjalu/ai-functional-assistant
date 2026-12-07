import { ScopePicker } from '../components/ScopePicker.jsx'
import { useEffect, useMemo, useRef, useState } from 'react'
import { MessageSquare, Pencil, Plus, Send, Sparkles, Trash2, X } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'

import { useAuth } from '../auth/AuthProvider.jsx'
import AssistantMessage from '../components/AssistantMessage.jsx'
import { Field, inputClass, primaryClass, secondaryClass } from '../components/ProjectControls.jsx'
import { ConfirmDialog, ErrorState, Modal } from '../components/WorkspaceUI.jsx'
import { PageSkeleton, SkeletonMessage, Skeleton, SkeletonList } from '../components/Skeletons.jsx'
import { assistantApi } from '../services/assistant.js'
import DocumentExports from '../components/DocumentExports.jsx'

const suggestions = [
  'What does this application do?',
  'Which business rules does the code enforce?',
  'Walk me through a documented workflow.',
]

const progressLabels = {
  preparing: 'Preparing question…',
  retrieving: 'Retrieving repository evidence…',
  waiting: 'Waiting for Ollama…',
  embedding: 'Preparing question embedding…',
  generating: 'Generating answer…',
  verifying: 'Verifying sources…',
  saving: 'Saving conversation…',
}

function History({ conversations, selection, choose, onMore, onRename, onDelete, busy, open }) {
  return <aside aria-label="Conversation history" className={(open ? 'block' : 'hidden') + ' min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-3 xl:block'}>
    <div className="flex items-center justify-between gap-2 px-1">
      <h2 className="text-sm font-semibold text-slate-800">Conversations</h2>
      <button type="button" className={secondaryClass + ' gap-1.5'} onClick={() => choose(null)} disabled={busy}>
        <Plus className="size-4" aria-hidden="true" /> New
      </button>
    </div>
    <div className="mt-3 max-h-[30dvh] space-y-1 overflow-y-auto xl:max-h-[55dvh]">
      {!conversations.length && <p className="px-2 py-3 text-sm text-slate-600">No conversations yet.</p>}
      {conversations.map((item) => <div key={item.id} className={'flex min-w-0 items-center gap-0.5 rounded-lg ' +
        (selection?.id === item.id ? 'bg-teal-50 text-teal-900 ring-1 ring-inset ring-teal-100' : 'hover:bg-slate-100')}>
        <button type="button" onClick={() => choose(item)} disabled={busy} title={item.title} aria-current={selection?.id === item.id ? 'true' : undefined}
          className="flex min-w-0 flex-1 items-center gap-2 px-2 py-2.5 text-left text-sm font-medium">
          <MessageSquare className="size-4 shrink-0" aria-hidden="true" /><span className="truncate">{item.title}</span>
        </button>
        <button type="button" className="rounded p-2 text-slate-600 hover:bg-white" aria-label={'Rename ' + item.title}
          disabled={busy} onClick={() => onRename(item)}><Pencil className="size-3.5" aria-hidden="true" /></button>
        <button type="button" className="rounded p-2 text-slate-600 hover:bg-white" aria-label={'Delete ' + item.title}
          disabled={busy} onClick={() => onDelete(item)}><Trash2 className="size-3.5" aria-hidden="true" /></button>
      </div>)}
      {onMore && <button type="button" className="px-2 py-2 text-sm font-medium text-teal-800 hover:underline"
        disabled={busy} onClick={onMore}>Older conversations</button>}
    </div>
  </aside>
}

function Workspace({ projectId, canExport }) {
  const { protectedRequest } = useAuth()
  const api = useMemo(() => assistantApi(protectedRequest, projectId), [protectedRequest, projectId])
  const [repositories, setRepositories] = useState(null)
  const [conversations, setConversations] = useState([])
  const [hasHistory, setHasHistory] = useState(false)
  const [hasMessages, setHasMessages] = useState(false)
  const [selected, setSelected] = useState(null)
  const [scope, setScope] = useState(null)
  const [messages, setMessages] = useState([])
  const [question, setQuestion] = useState('')
  const [pending, setPending] = useState('')
  const [failed, setFailed] = useState(null)
  const [stage, setStage] = useState('')
  const [loadingMessages, setLoadingMessages] = useState(false)
  const [error, setError] = useState('')
  const [historyOpen, setHistoryOpen] = useState(false)
  const [rename, setRename] = useState(null)
  const [remove, setRemove] = useState(null)
  const [managing, setManaging] = useState(false)
  const controller = useRef(null)
  const lastRequest = useRef(null)
  const localConversation = useRef(null)
  const thread = useRef(null)
  const selectedId = selected?.id
  const busy = Boolean(pending) || managing || loadingMessages
  const canAsk = Boolean(repositories?.length) && (scope === null || (scope.length > 0 &&
    scope.every((id) => repositories.some((repository) => repository.repository_id === id))))

  useEffect(() => {
    const request = new AbortController()
    Promise.all([api.repositories(request.signal), api.conversations(0, request.signal)]).then(([repos, history]) => {
      if (request.signal.aborted) return
      setRepositories(repos)
      setConversations(history)
      setHasHistory(history.length === 30)
    }).catch((failure) => {
      if (!request.signal.aborted) setError(failure.message)
    })
    return () => request.abort()
  }, [api])

  useEffect(() => {
    if (!selectedId) return
    if (localConversation.current === selectedId) {
      localConversation.current = null
      return
    }
    const request = new AbortController()
    api.messages(selectedId, 0, request.signal).then((history) => {
      if (request.signal.aborted) return
      setMessages(history)
      setHasMessages(history.length === 40)
    }).catch((failure) => {
      if (!request.signal.aborted) setError(failure.message)
    }).finally(() => {
      if (!request.signal.aborted) setLoadingMessages(false)
    })
    return () => request.abort()
  }, [api, selectedId])

  useEffect(() => () => controller.current?.abort(), [])

  function choose(item) {
    if (item && item.id === selectedId) return
    setSelected(item)
    setScope(item?.repository_ids ?? null)
    setQuestion('')
    setFailed(null)
    setMessages([])
    setHasMessages(false)
    setLoadingMessages(Boolean(item))
    setHistoryOpen(false)
    setError('')
  }

  async function older(kind) {
    setManaging(true)
    setError('')
    try {
      if (kind === 'messages') {
        const previous = await api.messages(selectedId, messages.length)
        setMessages([...previous, ...messages])
        setHasMessages(previous.length === 40)
      } else {
        const previous = await api.conversations(conversations.length)
        setConversations([...conversations, ...previous])
        setHasHistory(previous.length === 30)
      }
    } catch (failure) {
      setError(failure.message)
    } finally {
      setManaging(false)
    }
  }

  async function manage(item, title) {
    setManaging(true)
    setError('')
    try {
      if (title !== undefined) {
        const updated = await api.rename(item.id, title)
        if (selectedId === item.id) setSelected(updated)
        setConversations((previous) => [updated, ...previous.filter(({ id }) => id !== item.id)])
      } else {
        await api.remove(item.id)
        if (selectedId === item.id) choose(null)
        setConversations((previous) => previous.filter(({ id }) => id !== item.id))
      }
      setRename(null)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setManaging(false)
    }
  }

  function submit(event) {
    event.preventDefault()
    const asked = question.trim()
    if (!asked || !canAsk || busy || controller.current) return
    const body = { question: asked, conversation_id: selectedId ?? null, repository_ids: scope }
    const key = JSON.stringify(body)
    const id = lastRequest.current?.key === key ? lastRequest.current.id : api.requestId()
    setQuestion('')
    sendQuestion({ body, id, key })
  }

  async function sendQuestion(attempt) {
    if (busy || controller.current) return
    const { body, id } = attempt
    const asked = body.question
    const request = new AbortController()
    controller.current = request
    setFailed(null)
    setPending(asked)
    setStage('')
    setError('')
    lastRequest.current = attempt
    requestAnimationFrame(() => thread.current?.scrollTo({ top: thread.current.scrollHeight }))
    try {
      const response = await api.ask({ ...body, request_id: id }, request.signal, setStage)
      lastRequest.current = null
      const updated = selected ? { ...selected, repository_ids: body.repository_ids } : {
        id: response.conversation_id, title: asked.slice(0, 100), repository_ids: body.repository_ids,
      }
      if (!selected) localConversation.current = updated.id
      setSelected(updated)
      if (body.repository_ids !== scope) setScope(body.repository_ids)
      setConversations(previous => [updated, ...previous.filter(item => item.id !== updated.id)])
      setMessages((previous) => previous.some(message => message.id === response.message_id) ? previous : [...previous,
        { id, role: 'user', content: asked },
        { id: response.message_id, role: 'assistant', content: response.answer, status: response.status, sources: response.sources },
      ])
      requestAnimationFrame(() => thread.current?.scrollTo({ top: thread.current.scrollHeight }))
    } catch (failure) {
      setFailed({ ...attempt, error: request.signal.aborted ? 'Question cancelled.' : failure.message })
    } finally {
      controller.current = null
      setPending('')
      setStage('')
    }
  }

  return <div className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="truncate text-sm font-semibold text-slate-700">{selected?.title ?? 'New conversation'}</h2>
      {canExport && selected && !busy && <DocumentExports key={selected.id} project={projectId} request={protectedRequest} kind="conversation" source={selected} />}
      <button type="button" className={secondaryClass + ' gap-2 xl:hidden'} aria-expanded={historyOpen} onClick={() => setHistoryOpen(!historyOpen)}>
        <MessageSquare className="size-4" aria-hidden="true" /> History
      </button>
    </div>
    <div className="grid min-w-0 items-start gap-3 xl:grid-cols-[15rem_minmax(0,1fr)] xl:gap-5">
      {!repositories && !error ? <div className="hidden xl:block" role="status" aria-label="Loading conversation history"><SkeletonList /></div> :
        <History conversations={conversations} selection={selected} choose={choose} onRename={setRename} onDelete={setRemove}
          onMore={hasHistory ? () => older('history') : null} busy={busy} open={historyOpen} />}
      <section aria-label="Chat" className="min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-100 bg-slate-50/70 px-4 py-3 sm:px-6">
          {repositories ? <ScopePicker repositories={repositories} scope={scope} onChange={setScope} disabled={busy} />
            : !error && <div role="status" aria-label="Loading analyzed repositories"><Skeleton className="h-9 w-full" /></div>}
        </div>
        <div ref={thread} className="min-h-64 max-h-[54dvh] min-w-0 space-y-5 overflow-y-auto p-4 sm:p-6">
          {error && <ErrorState message={error} onRetry={() => { setError(''); setRefresh((value) => value + 1) }} />}
          {loadingMessages && <div role="status" aria-label="Loading conversation"><SkeletonMessage /></div>}
          {hasMessages && <button type="button" className="text-sm font-semibold text-teal-800 hover:underline" disabled={busy}
            onClick={() => older('messages')}>Load earlier messages</button>}
          {messages.map((message) => <AssistantMessage key={message.id} message={message} />)}
          {pending && <>
            <AssistantMessage message={{ role: 'user', content: pending }} />
            <div className="space-y-2" role="status">
              <span className="text-sm text-slate-600">{progressLabels[stage] ?? 'Submitting question…'}</span>
              <SkeletonMessage />
            </div>
          </>}
          {failed && <div className="space-y-2">
            <AssistantMessage message={{ role: 'user', content: failed.body.question }} />
            <ErrorState message={failed.error} />
            <div className="flex flex-wrap gap-2">
              <button type="button" className={secondaryClass} disabled={busy} onClick={() => sendQuestion(failed)}>Retry question</button>
              <button type="button" className={secondaryClass} disabled={busy || Boolean(question.trim())}
                onClick={() => { setQuestion(failed.body.question); setFailed(null) }}>Edit and resend</button>
            </div>
          </div>}
          {!messages.length && !loadingMessages && !pending && !failed && repositories && <div className="mx-auto max-w-xl py-5">
            <span className="grid size-10 place-items-center rounded-xl bg-teal-50 text-teal-700"><Sparkles className="size-5" aria-hidden="true" /></span>
            <h3 className="mt-3 text-xl font-semibold">Explore your indexed code</h3>
            {!repositories.length ? <p className="mt-2 text-sm text-slate-600">
              <Link className="font-semibold text-teal-800 underline" to={'/projects/' + projectId}>Analyze a connected repository</Link> in this project to ask questions.
            </p> : <div className="mt-4 flex flex-wrap gap-2">
              {suggestions.map((suggestion) => <button type="button" className={secondaryClass + ' text-left'} key={suggestion}
                onClick={() => setQuestion(suggestion)} disabled={!canAsk}>{suggestion}</button>)}
            </div>}
          </div>}
        </div>
        <form className="space-y-2 border-t border-slate-100 p-3 sm:p-4" onSubmit={submit}>
          {!canAsk && Boolean(repositories?.length) && <p className="text-sm text-slate-600">Choose at least one available analyzed repository or select all.</p>}
          <label className="sr-only" htmlFor="assistant-question">Ask a question</label>
          <textarea id="assistant-question" className={inputClass + ' min-h-16 resize-y'} rows={2} placeholder="Ask about functionality, rules, or workflows"
            maxLength={700} value={question} onChange={(event) => setQuestion(event.target.value)} disabled={!canAsk}
            onKeyDown={event => {
              if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return
              event.preventDefault()
              if (!busy) event.currentTarget.form.requestSubmit()
            }} />
          <div className="flex items-center justify-end gap-2">
            {pending && <button className={secondaryClass + ' gap-1'} type="button" onClick={() => controller.current?.abort()}>
              <X className="size-4" aria-hidden="true" /> Cancel
            </button>}
            <button type="submit" className={primaryClass + ' gap-2'} disabled={!canAsk || !question.trim() || busy}>
              <Send className="size-4" aria-hidden="true" /> Send question
            </button>
          </div>
        </form>
      </section>
    </div>
    <Modal open={Boolean(rename)} title="Rename conversation" onClose={() => setRename(null)}>
      {rename && <form className="mt-3 space-y-3" onSubmit={(event) => {
        event.preventDefault()
        const title = String(new FormData(event.currentTarget).get('title')).trim()
        if (title) manage(rename, title)
      }}>
        <Field label="Title"><input className={inputClass} name="title" defaultValue={rename.title} required maxLength={120} /></Field>
        <button className={primaryClass} type="submit" disabled={managing}>Save title</button>
      </form>}
    </Modal>
    <ConfirmDialog confirmation={remove ? {
      title: 'Delete conversation', message: 'This deletes your conversation and its messages.', action: 'Delete',
      run: () => manage(remove),
    } : null} onClose={() => setRemove(null)} />
  </div>
}

export default function Assistant() {
  const { protectedRequest } = useAuth()
  const [params, setParams] = useSearchParams()
  const [projects, setProjects] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const request = new AbortController()
    protectedRequest('/projects', { signal: request.signal }).then((items) => {
      if (!request.signal.aborted) setProjects(items.filter((item) => item.permissions.includes('ai_ask')))
    }).catch((failure) => {
      if (!request.signal.aborted) setError(failure.message)
    })
    return () => request.abort()
  }, [protectedRequest])
  const project = projects?.find(({ id }) => id === params.get('project')) ?? projects?.[0]
  return <div className="space-y-5">
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight text-slate-900">AI Assistant</h1>
        <p className="mt-1.5 text-sm text-slate-600">Ask functional questions about code indexed in your project.</p>
      </div>
      {project && <div className="w-full max-w-xs">
        <Field label="Project"><select className={inputClass} value={project.id}
          onChange={(event) => setParams({ project: event.target.value })}>
          {projects.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}
        </select></Field>
      </div>}
    </header>
    {error && <ErrorState message={error} />}
    {!projects && !error && <PageSkeleton page="assistant" heading={false} />}
    {projects && !project && <p className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-600">You have no projects available for the assistant.</p>}
    {project && <Workspace key={project.id} projectId={project.id} canExport={project.permissions.includes('document_export')} />}
  </div>
}
