import type {
  ApiErrorEnvelope,
  HealthResponse,
  PlatformSnapshot,
  ReadinessResponse,
  SystemInfoResponse,
} from '../types/system'

async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<{ status: number; data: T }> {
  const response = await fetch(url, {
    headers: { Accept: 'application/json' },
    cache: 'no-store',
    signal,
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

  return { status: response.status, data: parsed as T }
}

function extractErrorMessage(payload: unknown, status: number, url: string): string {
  if (payload && typeof payload === 'object' && 'error' in payload) {
    const envelope = payload as ApiErrorEnvelope
    if (envelope.error?.message) {
      return `${envelope.error.message} (${envelope.error.code})`
    }
  }
  return `Request to ${url} failed with HTTP ${status}.`
}

export async function fetchPlatformSnapshot(signal?: AbortSignal): Promise<PlatformSnapshot> {
  const [healthRes, readyRes, infoRes] = await Promise.all([
    fetchJson<HealthResponse>('/health', signal),
    fetchJson<ReadinessResponse>('/ready', signal),
    fetchJson<SystemInfoResponse>('/api/v1/system/info', signal),
  ])

  if (healthRes.status < 200 || healthRes.status >= 300) {
    throw new Error(extractErrorMessage(healthRes.data, healthRes.status, '/health'))
  }
  if (infoRes.status < 200 || infoRes.status >= 300) {
    throw new Error(extractErrorMessage(infoRes.data, infoRes.status, '/api/v1/system/info'))
  }
  // /ready legitimately returns HTTP 503 with a structured ReadinessResponse body.
  if (readyRes.status !== 200 && readyRes.status !== 503) {
    throw new Error(extractErrorMessage(readyRes.data, readyRes.status, '/ready'))
  }

  return {
    health: healthRes.data,
    readiness: readyRes.data,
    readinessStatusCode: readyRes.status,
    systemInfo: infoRes.data,
  }
}
