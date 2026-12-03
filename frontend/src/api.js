// Empty by default: the API is served from the same address as this page.
const BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

async function request(path, options) {
  let response
  try {
    response = await fetch(`${BASE}/api${path}`, options)
  } catch {
    throw new Error('Could not reach the server. Please try again.')
  }
  let body = null
  try { body = await response.json() } catch { /* not JSON: handled below */ }
  if (!response.ok || !body) throw new Error(body?.error || 'The server is not ready. Please try again in a minute.')
  return body
}

function form(file) {
  const data = new FormData()
  data.append('file', file)
  return { method: 'POST', body: data }
}

export const api = {
  health: () => request('/health'),
  items: () => request('/items').then((r) => r.items),
  upload: (file) => request('/upload', form(file)),
  ask: (message) => request('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message }),
  }),
  askFile: (file) => request('/chat/file', form(file)),
}
