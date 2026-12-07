const chatTimeout = 170000

export function requestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

export function assistantApi(request, projectId) {
  const base = '/projects/' + projectId
  const conversation = (id) => '/conversations/' + id
  return {
    repositories: (signal) => request(base + '/chat/repositories', { signal }),
    conversations: (offset, signal) => request(base + '/conversations?offset=' + offset, { signal }),
    messages: (id, offset, signal) => request(conversation(id) + '/messages?offset=' + offset, { signal }),
    rename: (id, title) => request(conversation(id), { method: 'PATCH', body: { title } }),
    remove: (id) => request(conversation(id), { method: 'DELETE' }),
    ask: (payload, signal, onProgress) => request(base + '/chat', { method: 'POST', body: payload, signal, onProgress, timeoutMs: chatTimeout }),
    requestId,
  }
}
