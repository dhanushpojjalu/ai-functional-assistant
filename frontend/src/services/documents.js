export const documentTypes = {
  impact: 'Enhancement Impact Report', conversation: 'AI Conversation Report', overview: 'Application Overview',
  rules: 'Business Rules', workflow: 'Functional Workflow',
}

export function documentApi(request, project) {
  const base = '/projects/' + project
  return {
    create: (body, signal) => request(base + '/documents', { method: 'POST', body, signal, timeoutMs: 60000 }),
    history: (offset, signal) => request(base + '/documents?offset=' + offset, { signal }),
    sources: (kind, offset, signal) => request(base + (kind === 'impact' ? '/impact-reports' : '/conversations') + '?offset=' + offset, { signal }),
    repositories: (signal) => request(base + '/chat/repositories', { signal }),
    messages: (id, offset, signal) => request('/conversations/' + id + '/messages?offset=' + offset, { signal }),
    read: (id, signal) => request('/documents/' + id, { signal }),
    rename: (id, title, signal) => request('/documents/' + id, { method: 'PATCH', body: { title }, signal }),
    remove: (id, signal) => request('/documents/' + id, { method: 'DELETE', signal }),
    async download(id, format, signal) {
      const blob = await request('/documents/' + id + '/download?format=' + format, { blob: true, signal, timeoutMs: 60000 })
      if (signal?.aborted) return
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      try {
        anchor.href = url
        anchor.download = 'afa-' + id + '.' + format
        document.body.append(anchor)
        anchor.click()
      } finally {
        anchor.remove()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    },
  }
}
