import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from './apiClient'

/** Research view switcher INSIDE the existing intelligence panel.
 * Reuses existing backend APIs; new order-flow endpoints accept only
 * caller-supplied exchange prints/book snapshots and never generate mock quotes.
 */
type Props = { api: string }

const VIEWS = [
  { id: 'overview', label: 'OVERVIEW' },
  { id: 'money-flow', label: 'MONEY FLOW' },
  { id: 'order-book', label: 'ORDER BOOK' },
  { id: 'footprint', label: 'FOOTPRINT / DELTA / CVD' },
  { id: 'level2', label: 'LEVEL-2 DEPTH' },
  { id: 'oi-funding', label: 'OI / FUNDING / BASIS' },
  { id: 'options', label: 'OPTIONS' },
  { id: 'liquidations', label: 'LIQUIDATIONS' },
  { id: 'backtesting', label: 'BACKTESTING' },
] as const

type ViewId = typeof VIEWS[number]['id']
type JsonObject = Record<string, unknown>

const SAMPLE_TRADES = [
  { timestamp: '2026-12-01T10:00:01Z', price: 100, quantity: 2, aggressor_side: 'buy' },
  { timestamp: '2026-12-01T10:00:05Z', price: 100, quantity: 1, aggressor_side: 'sell' },
  { timestamp: '2026-12-01T10:01:01Z', price: 101, quantity: 3, aggressor_side: 'buy' },
]

const SAMPLE_BOOK = {
  bids: [[100, 8], [99.5, 4]],
  asks: [[100.5, 6], [101, 2]],
  depth_levels: 2,
}

export default function ResearchViews({ api }: Props) {
  const [view, setView] = useState<ViewId>('overview')
  const [data, setData] = useState<JsonObject | null>(null)
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle')
  const [error, setError] = useState('')
  const [agentId, setAgentId] = useState('worker_001')
  const [symbol, setSymbol] = useState('BTCUSDT')
  const [sampleMode, setSampleMode] = useState(false)

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    setData(null)
    let route = ''
    let init: RequestInit = { credentials: 'include' }
    const routes: Partial<Record<ViewId, string>> = {
      overview: '/api/intelligence/board',
      'money-flow': '/api/intelligence/order-flow',
      'order-book': '/api/intelligence/order-book/replay',
      'oi-funding': '/api/intelligence/okx/derivatives',
      options: '/api/intelligence/deribit/options',
      liquidations: '/api/intelligence/liquidations',
      backtesting: `/api/paper/backtest/run?agent_id=${encodeURIComponent(agentId)}&symbol=${encodeURIComponent(symbol)}`,
    }

    if (view === 'footprint') {
      if (!sampleMode) {
        setState('idle')
        setError('No exchange trade stream is connected to this panel yet. Enable labelled sample input to test the calculation endpoint.')
        return
      }
      route = '/api/research/orderflow/footprint'
      init = {
        ...init, method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ price_tick: 1, bucket_seconds: 60, trades: SAMPLE_TRADES }),
      }
    } else if (view === 'level2') {
      if (!sampleMode) {
        setState('idle')
        setError('No live Level-2 snapshot source is connected to this panel yet. Enable labelled sample input to test the calculation endpoint.')
        return
      }
      route = '/api/research/orderflow/book-imbalance'
      init = {
        ...init, method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(SAMPLE_BOOK),
      }
    } else {
      route = routes[view] || ''
    }

    try {
      const response = await apiFetch(`${api}${route}`, init)
      const body = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`)
      setData(body as JsonObject)
      setState('idle')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Research view unavailable')
      setState('error')
    }
  }, [api, view, agentId, symbol, sampleMode])

  useEffect(() => {
    if (view === 'footprint' || view === 'level2') {
      setData(null)
      setState('idle')
      setError('')
      if (sampleMode) void load()
      else setError(
        view === 'footprint'
          ? 'No exchange trade stream is connected to this panel yet. Enable labelled sample input to test the calculation endpoint.'
          : 'No live Level-2 snapshot source is connected to this panel yet. Enable labelled sample input to test the calculation endpoint.'
      )
      return
    }
    void load()
  }, [view, load, sampleMode])

  return (
    <section className="research-views" aria-label="Market structure research views">
      <div className="research-views-head">
        <b>RESEARCH VIEWS</b>
        <div className="research-view-tabs" role="tablist">
          {VIEWS.map(item => (
            <button
              key={item.id} type="button" role="tab"
              aria-selected={view === item.id}
              className={view === item.id ? 'active' : ''}
              onClick={() => { setView(item.id); setData(null); setError('') }}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {view === 'backtesting' && (
        <div className="research-view-controls">
          <label>AGENT <input aria-label="Backtest agent" value={agentId} onChange={e => setAgentId(e.target.value)} /></label>
          <label>SYMBOL <input aria-label="Backtest symbol" value={symbol} onChange={e => setSymbol(e.target.value.toUpperCase())} /></label>
        </div>
      )}

      {(view === 'footprint' || view === 'level2') && (
        <div className="research-view-controls">
          <label>
            <input
              type="checkbox"
              aria-label="Use clearly labelled sample data"
              checked={sampleMode}
              onChange={event => setSampleMode(event.target.checked)}
            />
            USE LABELLED SAMPLE INPUT (NOT LIVE DATA)
          </label>
          <small>Until a verified exchange stream is connected, live mode is unavailable in this panel.</small>
        </div>
      )}

      <div className="research-view-actions">
        <button type="button" className="soft-btn" onClick={() => void load()} disabled={state === 'loading'}>
          {state === 'loading' ? 'LOADING…' : 'LOAD VIEW'}
        </button>
        <small>
          {sampleMode && (view === 'footprint' || view === 'level2')
            ? 'SAMPLE CALCULATION · NOT MARKET DATA'
            : 'Research calculations only. No broker execution or autonomous trading.'}
        </small>
      </div>

      {state === 'error' && <p className="news-error" role="alert">{error}</p>}
      {data && (
        <div className="research-view-result">
          {sampleMode && (view === 'footprint' || view === 'level2') && (
            <p className="research-note" role="status">
              SAMPLE INPUT · Not a live exchange observation, not a market quote and not a trading signal.
            </p>
          )}
          <pre data-testid="research-view-payload">{JSON.stringify(data, null, 2)}</pre>
          <p className="research-note">
            Source, event timestamps and status labels are preserved in the payload.
            Historical and derived values are never presented as live quotes.
          </p>
        </div>
      )}
    </section>
  )
}
