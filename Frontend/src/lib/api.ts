/** HTTP client for the backend. Paths are relative to /api/v1. */

const ORIGIN = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

type TokenSource = () => Promise<string>
let tokenSource: TokenSource | null = null

/** Attach an access token to every request. Without a source, requests are anonymous (demo mode). */
export function setTokenSource(source: TokenSource): void {
  tokenSource = source
}

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

/** Turn anything that was thrown into text for the user. */
export function errorMessage(error: unknown): string {
  return error instanceof Error && error.message ? error.message : 'Something went wrong. Please try again.'
}

async function readError(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => null)
  const detail = body && typeof body === 'object' && 'detail' in body ? body.detail : null
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    // Validation errors: [{ loc: ["body", "email"], msg: "..." }]
    return (detail as { loc: (string | number)[]; msg: string }[])
      .map(({ loc, msg }) => {
        const field = loc.slice(1).join(' ').replaceAll('_', ' ')
        const text = msg.replace(/^Value error, /, '')
        return field ? `${field}: ${text}` : text
      })
      .join('\n')
  }
  return response.status >= 500 ? 'The server could not answer. Please try again.' : `Request failed (${response.status}).`
}

async function send(method: string, path: string, body?: unknown): Promise<Response> {
  const headers = new Headers()
  if (tokenSource) headers.set('Authorization', `Bearer ${await tokenSource()}`)
  let payload: BodyInit | undefined
  if (body instanceof FormData) {
    payload = body
  } else if (body !== undefined) {
    headers.set('Content-Type', 'application/json')
    payload = JSON.stringify(body)
  }

  let response: Response
  try {
    response = await fetch(`${ORIGIN}/api/v1${path}`, { method, headers, body: payload })
  } catch {
    throw new ApiError('Could not reach the server. Check your connection.', 0)
  }
  if (!response.ok) throw new ApiError(await readError(response), response.status)
  return response
}

async function sendJson<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await send(method, path, body)
  return (response.status === 204 ? undefined : await response.json()) as T
}

export function saveFile(filename: string, content: Blob): void {
  const url = URL.createObjectURL(content)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const api = {
  get: <T>(path: string) => sendJson<T>('GET', path),
  post: <T = unknown>(path: string, body?: unknown) => sendJson<T>('POST', path, body),
  patch: <T = unknown>(path: string, body: unknown) => sendJson<T>('PATCH', path, body),
  delete: (path: string) => sendJson<void>('DELETE', path),

  /** Save a file that needs an authenticated request. */
  async download(path: string, filename: string): Promise<void> {
    saveFile(filename, await (await send('GET', path)).blob())
  },
}

/** Address of the live-update socket. Browsers cannot send headers on a socket, so the token is in the URL. */
export async function socketUrl(): Promise<string> {
  const url = new URL('/ws', ORIGIN || window.location.origin)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  if (tokenSource) url.searchParams.set('token', await tokenSource())
  return url.toString()
}
