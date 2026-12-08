import { test, expect } from '@playwright/test'

const quote = (overrides = {}) => ({
  symbol: 'BTCUSDT', name: 'Bitcoin / Tether', market_group: 'crypto',
  currency: 'USDT', last: 100.5, change_pct: 1.25, status: 'live',
  status_label: 'LIVE', source: 'binance_spot_public_aggTrade',
  timestamp: '2026-12-04T00:00:04Z', retrieved_at: '2026-12-04T00:00:05Z',
  ...overrides,
})

const snapshot = {
  generated_at: '2026-12-04T00:00:05Z',
  status: 'live',
  sources: {
    depth: 'binance_spot_public_partialDepth',
    trades: 'binance_spot_public_aggTrade',
    quote: 'binance_spot_public_aggTrade',
  },
  quote: {
    symbol: 'BTCUSDT', last: 100.5, status: 'live',
    source: 'binance_spot_public_aggTrade',
    timestamp: '2026-12-04T00:00:04Z', retrieved_at: '2026-12-04T00:00:05Z',
  },
  depth: {
    status: 'live',
    source: 'binance_spot_public_partialDepth',
    age_seconds: 0.4,
    bids: [[100, 2], [99, 3]],
    asks: [[101, 1], [102, 4]],
    metrics: {
      best_bid: 100,
      best_ask: 101,
      spread: 1,
      spread_bps: 99.5,
      bid_depth: 5,
      ask_depth: 5,
      imbalance: 0,
      pressure: 'balanced',
      heatmap: [
        { price_low: 99, price_high: 100, bid_volume: 3, ask_volume: 0, total_volume: 3, level_count: 1 },
        { price_low: 100, price_high: 101, bid_volume: 2, ask_volume: 1, total_volume: 3, level_count: 2 },
      ],
      large_orders: [],
      bid_concentration: { top_5_pct: 100 },
      ask_concentration: { top_5_pct: 100 },
    },
  },
  trades: {
    status: 'live',
    source: 'binance_spot_public_aggTrade',
    summary: {
      trade_count: 2,
      volume: 3,
      buy_volume: 2,
      sell_volume: 1,
      delta: 1,
      pressure_label: 'buy',
      vwap: 100.33,
      last_price: 100.5,
      first_timestamp: '2026-12-04T00:00:00Z',
      last_timestamp: '2026-12-04T00:00:04Z',
    },
    recent: [
      { timestamp: '2026-12-04T00:00:00Z', price: 100, quantity: 1, aggressor_side: 'buy', source: 'binance_spot_public_aggTrade' },
      { timestamp: '2026-12-04T00:00:04Z', price: 100.5, quantity: 2, aggressor_side: 'buy', source: 'binance_spot_public_aggTrade' },
    ],
  },
  research: {
    agent: { department: 'volume_liquidity', method: 'deterministic_evidence_summary_v1', mode: 'observations_only_not_predictions' },
    observations: [
      {
        kind: 'observation',
        topic: 'order_book_imbalance',
        statement: 'BTCUSDT displayed depth is balanced at the observed snapshot.',
        evidence: {},
      },
    ],
    predictions: [],
    recommendations: [],
  },
  data_note: 'All values are derived from the named provider observations.',
  research_only: true,
  broker_execution: false,
  real_money: false,
  order_routing: false,
}

const board = {
  markets: [
    {
      market_group: 'crypto',
      quotes: [quote()],
    },
    {
      market_group: 'forex',
      quotes: [quote({ symbol: 'EURUSD', market_group: 'forex', last: 1.08, currency: 'USD', status: 'historical', source: 'ecb-reference-rates', change_pct: null })],
    },
    {
      market_group: 'india',
      quotes: [quote({ symbol: 'RELIANCE', market_group: 'india', last: 2800, currency: 'INR', status: 'historical', source: 'yahoo-india-nse-bse' })],
    },
  ],
}

const commoditySnapshot = {
  ...snapshot,
  symbol: 'XAGUSD',
  market_group: 'commodities',
  status: 'unavailable',
  sources: { depth: null, trades: null, quote: 'siftingio-commodities' },
  quote: {
    symbol: 'XAGUSD', last: 30.5, status: 'historical',
    source: 'siftingio-commodities',
    timestamp: '2026-12-04T00:00:00Z', retrieved_at: '2026-12-04T00:00:05Z',
  },
  depth: { status: 'unavailable', source: null, reason: 'No order-book source for commodities', bids: [], asks: [] },
  trades: { status: 'unavailable', source: null, reason: 'No trade stream for commodities', recent: [] },
  research: { observations: [], predictions: [], recommendations: [] },
}

async function mockApi(page) {
  await page.route('http://127.0.0.1:8000/api/**', async (route) => {
    const url = new URL(route.request().url())
    let body = {}
    if (url.pathname === '/api/terminal/four-market') body = board
    else if (url.pathname === '/api/research/liquidity/snapshot') {
      body = url.searchParams.get('symbol') === 'XAGUSD' ? commoditySnapshot : snapshot
    } else if (url.pathname === '/api/workers') body = { workers: [
      { id: 'worker_001', name: 'Liquidity Researcher', department: 'volume_liquidity', skill_refs: ['trader-scanner'] },
    ] }
    else body = {}
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Access-Control-Allow-Origin': '*' },
      body: JSON.stringify(body),
    })
  })
}

test('classic liquidity terminal renders provider observations, not mock data', async ({ page }) => {
  await mockApi(page)
  await page.goto('/market-terminal.html')
  await expect(page.getByText('BTCUSDT').first()).toBeVisible()
  await expect(page.getByText('binance_spot_public_partialDepth').first()).toBeVisible()
  await expect(page.locator('#bids').getByText('100.00')).toBeVisible()
  await expect(page.locator('#asks').getByText('101.00')).toBeVisible()
  await expect(page.locator('#liquidityHeatmap').getByText(/99\.00/)).toBeVisible()
  await expect(page.locator('#researchObservations').getByText(/displayed depth is balanced/)).toBeVisible()
  await expect(page.locator('#agentGrid').getByText('Liquidity Researcher')).toBeVisible()
  await expect(page.getByText('68,242')).toHaveCount(0)
  await expect(page.getByText('STRONG BUY')).toHaveCount(0)
  await expect(page.getByText('AI AGENTS LIVE')).toHaveCount(0)
})

test('commodity selection shows unavailable depth instead of a synthetic book', async ({ page }) => {
  await mockApi(page)
  await page.goto('/market-terminal.html')
  await page.locator('#assetSelectTop').selectOption('XAGUSD')
  await expect(page.locator('#bids').getByText('DATA UNAVAILABLE')).toBeVisible()
  await expect(page.locator('#asks').getByText('DATA UNAVAILABLE')).toBeVisible()
  await expect(page.locator('#liquidityHeatmap').getByText('DATA UNAVAILABLE')).toBeVisible()
  await expect(page.locator('#depthSource').getByText(/No order-book source for commodities|DATA UNAVAILABLE/)).toBeVisible()
})

test('terminal has no horizontal overflow with the 3D styling', async ({ page }) => {
  await mockApi(page)
  await page.goto('/market-terminal.html')
  const fits = await page.evaluate(
    () => document.documentElement.scrollWidth <= window.innerWidth + 1,
  )
  expect(fits).toBe(true)
})
