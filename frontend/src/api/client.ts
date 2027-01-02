import type { ApiErrorEnvelope } from '../types/system'

export async function apiRequest<T>(
  url: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers)
  headers.set('Accept', 'application/json')
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const response = await fetch(url, {
    ...options,
    headers,
    cache: 'no-store',
  })

  const text = await response.text()
  let parsed: unknown = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      throw new Error(`Received non-JSON response from ${url} (HTTP ${response.status}).`)
    }
  }

  if (!response.ok) {
    if (parsed && typeof parsed === 'object' && 'error' in parsed) {
      const env = parsed as ApiErrorEnvelope
      throw new Error(env.error?.message || `HTTP ${response.status} from ${url}`)
    }
    throw new Error(`Request to ${url} failed with HTTP ${response.status}.`)
  }

  return parsed as T
}
