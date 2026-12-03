const ACTOR_HEADER = 'X-Actor-Email'

async function errorFromResponse(res) {
  let data = null
  try {
    data = await res.json()
  } catch {
    // fall through to a status-only message
  }
  const detail = data && data.detail !== undefined ? data.detail : data
  const message =
    (typeof detail === 'string' && detail) ||
    (detail && (detail.message || detail.error)) ||
    `Request failed (${res.status})`
  const error = new Error(message)
  error.status = res.status
  error.data = data
  return error
}

export async function apiFetch(path, { actor, method = 'GET', body, idempotencyKey, signal } = {}) {
  const headers = { [ACTOR_HEADER]: actor }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey

  const res = await fetch(path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  })
  if (!res.ok) throw await errorFromResponse(res)
  return res.json()
}

export async function downloadCsv(path, actor) {
  const res = await fetch(path, { headers: { [ACTOR_HEADER]: actor } })
  if (!res.ok) throw await errorFromResponse(res)

  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'certificates.csv'
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
