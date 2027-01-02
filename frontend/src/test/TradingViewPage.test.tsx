import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { handoff, type Ticket } from '../api/handoff'
import { TradingViewPage } from '../pages/TradingViewPage'

const idle = { mode: 'PAPER', connection: 'external_only', outstanding: null } as const

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false }
  vi.spyOn(handoff, 'status').mockResolvedValue(idle)
  vi.spyOn(handoff, 'preview').mockImplementation(async (ticket: Ticket) => ({
    intent: 'local-id', expires: new Date(Date.now() + 60000).toISOString(),
    review: {
      ticket, provider: 'angel_one', quote_id: 'quote', as_of: new Date().toISOString(),
      reference: '50', notional: '100', estimated_loss: '0', maximum_loss: '0',
      lot: 1, tick: '0.05', tool: 'paper tool',
    },
  }))
  vi.spyOn(handoff, 'approve').mockResolvedValue({ instruction: 'Personal review only' })
  vi.spyOn(handoff, 'reconcile').mockResolvedValue(idle)
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function fill(label: string | RegExp, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
}

function click(name: string) {
  fireEvent.click(screen.getByRole('button', { name }))
}

async function selectAccount(id = '123') {
  await waitFor(() => expect(screen.getByLabelText('Target paper account ID')).toBeEnabled())
  fill('Target paper account ID', id)
  click('Select account')
  fill(/Client access/, 'verified')
}

async function openTicket(action: string, side: string) {
  render(<TradingViewPage />)
  await selectAccount()
  fill('Action', action)
  fill('Side', side)
  if (action === 'modify' || action === 'cancel') fill('Target order ID', '45')
  if (action !== 'close') fill('Limit price', '50')
  fill('Symbol', 'NSE:TEST')
  fill('Quantity', '2')
  fill('Available budget', '100')
  fill('Planned available shares', '2')
  fill('Other exposure', '0')
  fill('Other positions', '0')
  fill('Loss budget already used', '0')
  click('Review risk')
  await screen.findByRole('dialog')
}

it.each([['place', 'BUY'], ['place', 'SELL'], ['modify', 'BUY'], ['cancel', 'BUY'], ['close', 'SELL']])(
  'requires explicit approval of %s %s and handles rejection', async (action, side) => {
    await openTicket(action, side)
    expect(handoff.preview).toHaveBeenCalledWith(expect.objectContaining({
      action, side, account: '123', quantity: 2, symbol: 'NSE:TEST',
    }))
    expect(screen.getByRole('button', { name: 'Approve handoff' })).toBeDisabled()
    expect(handoff.approve).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('checkbox'))
    click('Approve handoff')
    await screen.findByText('Reconciliation required')
    expect(handoff.approve).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('Private handoff')).toHaveValue('Personal review only')
    fill('User-reported outcome', 'pending')
    expect(screen.getByRole('button', { name: 'Record my check' })).toBeDisabled()
    fill('User-reported outcome', 'rejected')
    fireEvent.click(screen.getByRole('checkbox'))
    click('Record my check')
    await screen.findByText(/outcome for 123 · rejected/)
    expect(handoff.reconcile).toHaveBeenCalledWith('local-id', '123', 'rejected', 'verified')
    expect(screen.queryByLabelText('Private handoff')).toBeNull()
  },
)

it('clears the draft and permissions on account change', async () => {
  await openTicket('place', 'BUY')
  click('Back to ticket')
  fill('Target paper account ID', '456')
  click('Select account')
  expect(screen.getByLabelText('Symbol')).toHaveValue('')
  expect(screen.getByLabelText(/Client access/)).toHaveValue('unverified')
  expect(screen.getByLabelText<HTMLTextAreaElement>('Portfolio review request').value).toContain('456 only')
  expect(handoff.approve).not.toHaveBeenCalled()
})

it('fails closed on an ambiguous response without a second call', async () => {
  vi.mocked(handoff.approve).mockRejectedValue(new Error('Connection lost'))
  await openTicket('place', 'BUY')
  fireEvent.click(screen.getByRole('checkbox'))
  click('Approve handoff')
  await screen.findByText(/Never resend/)
  expect(screen.queryByText('Review risk')).toBeNull()
  expect(handoff.approve).toHaveBeenCalledTimes(1)
})

it('restores the lock without reissuing the instruction', async () => {
  vi.mocked(handoff.status).mockResolvedValue({ ...idle, outstanding: 'previous' })
  render(<TradingViewPage />)
  await screen.findByText('Reconciliation required')
  expect(screen.queryByLabelText('Private handoff')).toBeNull()
  expect(screen.queryByText('Review risk')).toBeNull()
})
