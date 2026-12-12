import { describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'
import { clickTab, json, setupApp } from './helpers'

const board = () => ({
  generated_at: '2026-12-04T00:00:00Z', mode: 'four_market_research_terminal',
  market_groups: ['us', 'india', 'forex', 'crypto'], markets: [],
  totals: { markets: 0, quotes: 0, usable: 0, unavailable: 0, stale: 0 },
  legend: { labels: [], stale_rule: '' }, providers: { note: '' }, attested_sources: [],
  execution: { paper_trading: false, broker_execution: false, real_money: false },
})

const ROUTES = {
  'GET /api/terminal/four-market': () => json(board()),
  'GET /api/terminal/bars/intervals': () => json({ intervals: [] }),
  'GET /api/intelligence/board': () => json({ venues: [] }),
  'GET /api/intelligence/order-flow': () => json({ summary: { flow_direction: 'unavailable' } }),
  'GET /api/intelligence/order-book/replay': () => json({
    replay: { valid: false, status: 'unavailable_sequence_gap_or_missing_snapshot' },
  }),
  'GET /api/intelligence/okx/derivatives': () => json({ source: 'okx-public', funding_rate: 0.0001 }),
  'GET /api/intelligence/deribit/options': () => json({ options: { count: 2 } }),
  'GET /api/intelligence/liquidations': () => json({ liquidation_events: 0 }),
  'GET /api/paper/backtest/run': () => json({ mode: 'historical_backtest', broker_execution: false }),
  'POST /api/research/orderflow/footprint': () => json({
    method: 'exchange_aggressor_trade_footprint_v1',
    summary: { trade_count: 3, buy_volume: 5, sell_volume: 1, delta: 4, cumulative_delta: 4 },
    research_only: true, broker_execution: false,
  }),
  'POST /api/research/orderflow/book-imbalance': () => json({
    method: 'level2_depth_imbalance_v1',
    bid_depth: 12, ask_depth: 8, imbalance: 0.2, research_only: true, broker_execution: false,
  }),
}

describe('Market structure research views', () => {
  it('offers existing research views and new order-flow views', async () => {
    const { user } = setupApp(ROUTES)
    await clickTab(user, 'FOUR MARKETS')
    const views = await screen.findByRole('region', { name: 'Market structure research views' })
    for (const label of ['OVERVIEW', 'MONEY FLOW', 'ORDER BOOK', 'FOOTPRINT / DELTA / CVD',
                         'LEVEL-2 DEPTH', 'OI / FUNDING / BASIS', 'OPTIONS',
                         'LIQUIDATIONS', 'BACKTESTING']) {
      expect(within(views).getByRole('tab', { name: label })).toBeInTheDocument()
    }
  })

  it('shows disconnected-feed guidance without sending a sample request', async () => {
    const { user, calls } = setupApp(ROUTES)
    await clickTab(user, 'FOUR MARKETS')
    const views = await screen.findByRole('region', { name: 'Market structure research views' })
    await user.click(within(views).getByRole('tab', { name: 'FOOTPRINT / DELTA / CVD' }))
    expect(within(views).getByText(/No exchange trade stream is connected/)).toBeInTheDocument()
    expect(calls.some(c => c.url.includes('/api/research/orderflow/footprint'))).toBe(false)
  })

  it('labels sample footprint output as non-live', async () => {
    const { user, calls } = setupApp(ROUTES)
    await clickTab(user, 'FOUR MARKETS')
    const views = await screen.findByRole('region', { name: 'Market structure research views' })
    await user.click(within(views).getByRole('tab', { name: 'FOOTPRINT / DELTA / CVD' }))
    await user.click(within(views).getByRole('checkbox', { name: 'Use clearly labelled sample data' }))
    await user.click(within(views).getByRole('button', { name: 'LOAD VIEW' }))
    expect(await within(views).findByTestId('research-view-payload')).toHaveTextContent('exchange_aggressor_trade_footprint_v1')
    expect(within(views).getByText(/SAMPLE INPUT.*Not a live exchange observation/)).toBeInTheDocument()
    expect(calls.some(c => c.url.includes('/api/research/orderflow/footprint') && c.init?.method === 'POST')).toBe(true)
  })

  it('labels sample Level-2 output as non-live', async () => {
    const { user, calls } = setupApp(ROUTES)
    await clickTab(user, 'FOUR MARKETS')
    const views = await screen.findByRole('region', { name: 'Market structure research views' })
    await user.click(within(views).getByRole('tab', { name: 'LEVEL-2 DEPTH' }))
    await user.click(within(views).getByRole('checkbox', { name: 'Use clearly labelled sample data' }))
    await user.click(within(views).getByRole('button', { name: 'LOAD VIEW' }))
    expect(await within(views).findByTestId('research-view-payload')).toHaveTextContent('level2_depth_imbalance_v1')
    expect(within(views).getByText(/SAMPLE INPUT.*Not a live exchange observation/)).toBeInTheDocument()
    expect(calls.some(c => c.url.includes('/api/research/orderflow/book-imbalance') && c.init?.method === 'POST')).toBe(true)
  })

  it('loads order-book replay and shows sequence-gap status', async () => {
    const { user, calls } = setupApp(ROUTES)
    await clickTab(user, 'FOUR MARKETS')
    const views = await screen.findByRole('region', { name: 'Market structure research views' })
    await user.click(within(views).getByRole('tab', { name: 'ORDER BOOK' }))
    expect(await within(views).findByTestId('research-view-payload')).toHaveTextContent('unavailable_sequence_gap_or_missing_snapshot')
    expect(calls.some(c => c.url.includes('/api/intelligence/order-book/replay'))).toBe(true)
  })

  it('shows backtesting as historical research with no execution', async () => {
    const { user } = setupApp(ROUTES)
    await clickTab(user, 'FOUR MARKETS')
    const views = await screen.findByRole('region', { name: 'Market structure research views' })
    await user.click(within(views).getByRole('tab', { name: 'BACKTESTING' }))
    expect(await within(views).findByTestId('research-view-payload')).toHaveTextContent('historical_backtest')
    expect(within(views).getByText(/No broker execution or autonomous trading/)).toBeInTheDocument()
    expect(within(views).getByText(/never presented as live quotes/)).toBeInTheDocument()
  })

  it('clears a previously loaded payload when a reload fails', async () => {
    let fail = false
    const { user } = setupApp({
      ...ROUTES,
      'GET /api/intelligence/board': () => fail
        ? json({ detail: 'board unavailable' }, 502)
        : json({ venues: [] }),
    })
    await clickTab(user, 'FOUR MARKETS')
    const views = await screen.findByRole('region', { name: 'Market structure research views' })
    expect(await within(views).findByTestId('research-view-payload')).toBeInTheDocument()
    fail = true
    await user.click(within(views).getByRole('button', { name: 'LOAD VIEW' }))
    expect(await within(views).findByRole('alert')).toHaveTextContent('board unavailable')
    expect(within(views).queryByTestId('research-view-payload')).not.toBeInTheDocument()
  })

  it('surfaces unavailable providers instead of inventing data', async () => {
    const { user } = setupApp({
      ...ROUTES,
      'GET /api/intelligence/deribit/options': () => json({ detail: 'provider unavailable' }, 502),
    })
    await clickTab(user, 'FOUR MARKETS')
    const views = await screen.findByRole('region', { name: 'Market structure research views' })
    await user.click(within(views).getByRole('tab', { name: 'OPTIONS' }))
    expect(await within(views).findByRole('alert')).toHaveTextContent('provider unavailable')
    expect(within(views).queryByTestId('research-view-payload')).not.toBeInTheDocument()
  })
})
