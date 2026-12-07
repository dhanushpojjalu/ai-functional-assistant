export async function checkApiHealth(signal) {
  const response = await fetch('/api/health', {
    cache: 'no-store',
    signal: AbortSignal.any([signal, AbortSignal.timeout(5000)]),
  })
  if (!response.ok || (await response.json()).status !== 'ok') {
    throw new Error('Backend health check failed')
  }
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

async function readProgress(response, onProgress) {
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let pending = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      pending += decoder.decode(value, { stream: true })
      let end
      while ((end = pending.indexOf('\n')) !== -1) {
        const line = pending.slice(0, end)
        pending = pending.slice(end + 1)
        if (!line.trim()) continue
        const event = JSON.parse(line)
        if (event.type === 'progress') onProgress(event.stage)
        if (event.type === 'answer') return event.answer
        if (event.type === 'error') throw new ApiError(event.status, event.message)
      }
      if (pending.length > 96000) break
    }
    throw new ApiError(0, 'The assistant connection ended before an answer arrived. Try again.')
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError(0, 'The assistant connection ended before an answer arrived. Try again.')
  } finally {
    await reader.cancel().catch(() => {})
  }
}

export async function requestApi(path, { token, body, blob = false, timeoutMs = 20000, onProgress, ...options } = {}) {
  const timeout = AbortSignal.timeout(timeoutMs)
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout
  let response
  try {
    response = await fetch('/api/v1' + path, {
      ...options,
      signal,
      cache: 'no-store',
      headers: {
        ...(token ? { Authorization: 'Bearer ' + token } : {}),
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(onProgress ? { Accept: 'application/x-ndjson' } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (options.signal?.aborted) throw error
    throw new ApiError(0, 'The application server could not be reached.')
  }
  if (response.status === 204) return null
  if (response.ok && blob) return response.blob()
  if (response.ok && onProgress && response.body && response.headers.get('Content-Type')?.includes('application/x-ndjson')) {
    return readProgress(response, onProgress)
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    throw new ApiError(response.status, typeof data?.detail === 'string' ? data.detail : 'The request could not be completed.')
  }
  if (data === null) throw new ApiError(response.status, 'The application server returned an unexpected response.')
  return data
}
