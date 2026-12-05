// One fetch wrapper for the SmartHotspot API (SDD 8.1): session cookie + CSRF header,
// and the single error shape {"error": {"code", "message", "details"}}.

export class ApiError extends Error {
  status: number
  code: string
  details: Record<string, unknown>
  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
  /** Field errors from DRF validation, for forms. */
  fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {}
    for (const [key, value] of Object.entries(this.details ?? {})) {
      out[key] = Array.isArray(value) ? String(value[0]) : String(value)
    }
    return out
  }
}

export type Page<T> = { results: T[]; next: string | null; previous: string | null }

function cookie(name: string): string {
  const match = document.cookie.split('; ').find((part) => part.startsWith(name + '='))
  return match ? decodeURIComponent(match.slice(name.length + 1)) : ''
}

async function csrfToken(): Promise<string> {
  const existing = cookie('csrftoken')
  if (existing) return existing
  const response = await fetch('/api/v1/auth/csrf', { credentials: 'same-origin' })
  const body = await response.json()
  return body.csrf_token as string
}

type Options = { method?: string; body?: unknown; headers?: Record<string, string> }

export async function api<T = unknown>(path: string, options: Options = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = { Accept: 'application/json', ...options.headers }
  if (method !== 'GET') {
    headers['X-CSRFToken'] = await csrfToken()
    if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  }
  let response: Response
  try {
    response = await fetch(path, {
      method,
      headers,
      credentials: 'same-origin',
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    })
  } catch {
    throw new ApiError(0, 'network_error', 'No connection to the server. Check your internet and try again.')
  }
  if (response.status === 204) return undefined as T
  const text = await response.text()
  const data = text ? safeJson(text) : null
  if (!response.ok) {
    const error = (data as { error?: { code?: string; message?: string; details?: Record<string, unknown> } })?.error
    throw new ApiError(
      response.status,
      error?.code ?? 'http_' + response.status,
      error?.message ?? `The server answered ${response.status}.`,
      error?.details ?? {},
    )
  }
  return data as T
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

/** Lists come either as a plain array or as a cursor page; screens want rows. */
export function rows<T>(data: T[] | Page<T> | undefined): T[] {
  if (!data) return []
  return Array.isArray(data) ? data : data.results
}

export function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value))
  }
  const text = search.toString()
  return text ? '?' + text : ''
}

/** Follow a cursor page link from the API, keeping it same-origin. */
export function nextPath(url: string | null): string | null {
  if (!url) return null
  const parsed = new URL(url, window.location.origin)
  return parsed.pathname + parsed.search
}

/** Upload one file as multipart form data (the portal logo). */
export async function upload(path: string, field: string, file: File, method = 'PUT'): Promise<void> {
  const body = new FormData()
  body.append(field, file)
  const response = await fetch(path, {
    method,
    body,
    credentials: 'same-origin',
    headers: { 'X-CSRFToken': await csrfToken(), Accept: 'application/json' },
  })
  if (!response.ok) {
    const data = safeJson(await response.text()) as { error?: { code?: string; message?: string } } | null
    throw new ApiError(response.status, data?.error?.code ?? 'upload_failed', data?.error?.message ?? 'The upload failed.')
  }
}
