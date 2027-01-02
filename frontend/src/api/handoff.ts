import { apiRequest } from './client'

export type Action = 'place' | 'modify' | 'cancel' | 'close'
export type Kind = 'market' | 'limit' | 'stop'
export type Outcome = 'pending' | 'unknown' | 'working' | 'filled' | 'rejected' | 'cancelled' | 'not_sent'
export interface Ticket {
  account: string
  action: Action
  side: 'BUY' | 'SELL'
  symbol: string
  quantity: number
  kind: Kind
  order_id: string | null
  price: string | null
  stop_loss: string | null
  take_profit: string | null
  cash: string
  shares: number
  loss_used: string
  other_exposure: string
  other_positions: number
}

export interface Preview {
  intent: string
  expires: string
  review: {
    ticket: Ticket
    provider: string
    quote_id: string
    as_of: string
    reference: string
    notional: string
    estimated_loss: string
    maximum_loss: string
    lot: number
    tick: string
    tool: string
  }
}

interface State {
  outstanding: string | null
  mode: 'PAPER'
  connection: 'external_only'
}

const base = '/api/v1/paper-handoff'
function post<T>(path: string, data: object) {
  return apiRequest<T>(base + path, { method: 'POST', body: JSON.stringify(data) })
}

export const handoff = {
  status: () => apiRequest<State>(base),
  preview: (ticket: Ticket) => post<Preview>('/preview', ticket),
  approve: ({ intent, review }: Preview) =>
    post<{ instruction: string }>('/approve', {
      intent, ticket: review.ticket, approved: true, access: 'verified',
    }),
  reconcile: (intent: string, account: string, outcome: Outcome, access: string) =>
    post<State>('/reconcile', { intent, account, outcome, access, checked: true }),
}
