import { assistantApi, requestId } from './assistant.js'

export function impactApi(request, project) {
  const base = '/projects/' + project
  const report = (id) => '/impact-reports/' + id
  return {
    repositories: assistantApi(request, project).repositories,
    history: (offset, signal) => request(base + '/impact-reports?offset=' + offset, { signal }),
    generate: (body, signal) => request(base + '/impact', { method: 'POST', body, timeoutMs: 170000, signal }),
    read: (id, signal) => request(report(id), { signal }),
    rename: (id, title, signal) => request(report(id), { method: 'PATCH', body: { title }, signal }),
    remove: (id, signal) => request(report(id), { method: 'DELETE', signal }),
    requestId,
  }
}
