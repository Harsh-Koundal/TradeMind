export type ExecutionMode = 'PAPER'

export interface ComponentCheck {
  status: 'ok' | 'unavailable' | 'pending'
  detail: string
}

export interface HealthResponse {
  status: 'ok'
  app_name: string
  version: string
  environment: string
  execution_mode: ExecutionMode
  timestamp: string
}

export interface ReadinessResponse {
  status: 'ready' | 'not_ready'
  execution_mode: ExecutionMode
  timestamp: string
  checks: Record<string, ComponentCheck>
}

export interface PlatformCapabilities {
  paper_mode_only: true
  localhost_only_default: boolean
  market_data: boolean
  strategies: boolean
  ai_research: boolean
  automation: boolean
  broker_execution: false
  live_trading: false
}

export interface SystemInfoResponse {
  app_name: string
  version: string
  environment: string
  phase: string
  execution_mode: ExecutionMode
  supported_execution_modes: ExecutionMode[]
  default_base_currency: string
  localhost_only: boolean
  capabilities: PlatformCapabilities
  timestamp: string
}

export interface ApiErrorEnvelope {
  error: {
    code: string
    message: string
    request_id: string
    details: unknown
  }
}

export interface PlatformSnapshot {
  health: HealthResponse
  readiness: ReadinessResponse
  readinessStatusCode: number
  systemInfo: SystemInfoResponse
}
