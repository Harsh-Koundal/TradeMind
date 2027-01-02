import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import type { HealthResponse, ReadinessResponse, SystemInfoResponse } from '../types/system'

const mockHealth: HealthResponse = {
  status: 'ok',
  app_name: 'TradeMind AI',
  version: '0.1.0',
  environment: 'development',
  execution_mode: 'PAPER',
  timestamp: '2027-01-01T12:00:00Z',
}

const mockReady: ReadinessResponse = {
  status: 'ready',
  execution_mode: 'PAPER',
  timestamp: '2027-01-01T12:00:00Z',
  checks: {
    database: { status: 'ok', detail: 'Database connection is healthy.' },
    migrations: { status: 'ok', detail: 'Schema is at head revision (20270101_0001).' },
  },
}

const mockInfo: SystemInfoResponse = {
  app_name: 'TradeMind AI',
  version: '0.1.0',
  environment: 'development',
  phase: 'Phase 11 — Personal Paper Handoff',
  execution_mode: 'PAPER',
  supported_execution_modes: ['PAPER'],
  default_base_currency: 'USD',
  localhost_only: true,
  capabilities: {
    paper_mode_only: true,
    localhost_only_default: true,
    market_data: true,
    strategies: true,
    ai_research: true,
    automation: true,
    broker_execution: false,
    live_trading: false,
  },
  timestamp: '2027-01-01T12:00:00Z',
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('App', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders healthy PAPER mode dashboard and disabled future capabilities', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url === '/health') return jsonResponse(mockHealth)
      if (url === '/ready') return jsonResponse(mockReady)
      if (url === '/api/v1/system/info') return jsonResponse(mockInfo)
      return jsonResponse({}, 404)
    })

    render(<App />)

    expect(screen.getByRole('status')).toHaveTextContent(/Checking backend health/i)

    await waitFor(() => {
      expect(screen.getByText('Ready')).toBeInTheDocument()
    })

    expect(screen.getByText('Phase 11')).toBeInTheDocument()
    expect(screen.getByText('Paper Mode Only')).toBeInTheDocument()
    expect(screen.getByText('Database connection is healthy.')).toBeInTheDocument()
    expect(screen.getByText('Live real-money trading')).toBeInTheDocument()
    expect(screen.getAllByText('Disabled')).toHaveLength(2)
  })

  it('displays degraded state when /ready returns HTTP 503', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url === '/health') return jsonResponse(mockHealth)
      if (url === '/ready') {
        return jsonResponse(
          {
            ...mockReady,
            status: 'not_ready',
            checks: {
              database: { status: 'unavailable', detail: 'Database unavailable.' },
              migrations: { status: 'unavailable', detail: 'Skipped migration check.' },
            },
          },
          503,
        )
      }
      if (url === '/api/v1/system/info') return jsonResponse(mockInfo)
      return jsonResponse({}, 404)
    })

    render(<App />)

    await waitFor(() => {
      expect(screen.getByText('Not Ready')).toBeInTheDocument()
    })

    expect(screen.getByText('HTTP 503 from /ready')).toBeInTheDocument()
    expect(screen.getByText('Database unavailable.')).toBeInTheDocument()
  })

  it('displays error banner when backend is unreachable', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))

    render(<App />)

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Failed to fetch')
    })

    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})
