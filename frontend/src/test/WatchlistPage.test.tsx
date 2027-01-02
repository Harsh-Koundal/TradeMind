import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { tradingApi } from '../api/trading'
import { WatchlistPage } from '../pages/WatchlistPage'
import type { InstrumentListResponse } from '../types/trading'

afterEach(() => vi.restoreAllMocks())

it('keeps the latest search results when the initial request finishes last', async () => {
  let finishInitial!: (response: InstrumentListResponse) => void
  const initial = new Promise<InstrumentListResponse>((resolve) => {
    finishInitial = resolve
  })
  vi.spyOn(tradingApi, 'getQuotes').mockResolvedValue([])
  vi.spyOn(tradingApi, 'listInstruments')
    .mockReturnValueOnce(initial)
    .mockResolvedValue({
      total: 1, limit: 100, offset: 0,
      items: [{
        id: 'test', symbol: 'SBIN', exchange: 'NSE', name: 'Example',
        asset_class: 'EQUITY', currency: 'INR', is_active: true, active_mapping: null,
      }],
    })

  render(<WatchlistPage liveQuotes={[]} providerName="fixture" onOpenChart={vi.fn()} />)
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'SBIN' } })
  expect(await screen.findByText('SBIN')).toBeInTheDocument()
  await act(async () => {
    finishInitial({ total: 0, limit: 100, offset: 0, items: [] })
    await initial
  })
  expect(screen.getByText('SBIN')).toBeInTheDocument()
})
