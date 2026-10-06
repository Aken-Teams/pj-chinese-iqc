const BASE_URL = '/api'

function getToken(): string | null {
  const auth = localStorage.getItem('iqc-auth-token')
  return auth
}

/**
 * A failed response, with the server's `detail` kept intact.
 *
 * FastAPI returns a plain string for most errors but an object when the caller
 * needs to act on the refusal rather than just show it — re-judging a confirmed
 * lot comes back as 409 with what would be undone. Flattening that to a message
 * string lost the only part the dialog needed.
 */
export class ApiError extends Error {
  readonly status: number
  readonly detail: unknown

  constructor(status: number, detail: unknown) {
    super(
      typeof detail === 'string' ? detail
        : (detail && typeof detail === 'object' && 'message' in detail
            ? String((detail as { message: unknown }).message)
            : `API Error ${status}`),
    )
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }

  /** The structured body of a refusal the caller is expected to handle. */
  code(): string | null {
    const d = this.detail
    return d && typeof d === 'object' && 'code' in d
      ? String((d as { code: unknown }).code)
      : null
  }
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string>),
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }
  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }

  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  })

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    const error = new ApiError(res.status, err.detail)
    // A token issued before the last forced logout. Clearing it here rather
    // than leaving each page to handle a 401 is what makes a deploy actually
    // return people to the login screen — otherwise the tab keeps retrying
    // with a token the server will never accept again. No banner: the login
    // screen already says what to do, and an explanation nobody asked for
    // reads as an error rather than as a normal sign-in.
    if (res.status === 401 && error.code() === 'session_expired') {
      localStorage.removeItem('iqc-auth')
      localStorage.removeItem('iqc-auth-token')
      window.location.assign('/login')
    }
    throw error
  }

  // A 204 carries no body, and parsing one as JSON throws — a DELETE that
  // succeeded would surface to the caller as a failure.
  if (res.status === 204 || res.headers.get('content-length') === '0') {
    return undefined as T
  }
  return res.json()
}

export function setToken(token: string) {
  localStorage.setItem('iqc-auth-token', token)
}

export function clearToken() {
  localStorage.removeItem('iqc-auth-token')
}
