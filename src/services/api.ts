const BASE_URL = '/api'

function getToken(): string | null {
  const auth = localStorage.getItem('iqc-auth-token')
  return auth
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
    throw new Error(err.detail || `API Error ${res.status}`)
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
