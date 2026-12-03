import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from './api'

type JsonObject = Record<string, unknown>
type ViewId = 'overview' | 'money-flow' | 'order-book' | 'footprint' | 'level2' | 'oi-funding' | 'options' | 'liquidations' | 'backtesting'

type Props = { api: string }

const SAMPLE_TRADES = [
  { price: 64000, quantity: 0.4, timestamp: '2026-12-04T00:00:00Z', aggressor_side: 'buy' },
  { price: 64000, quantity: 0.2, timestamp: '2026-12-04T00:00:15Z', aggressor_side: 'sell' },
  { price: 64001, quantity: 0.6, timestamp: '2026-12-04T00:00:30Z', aggressor_side: 'buy' },
]

const SAMPLE_BOOK = {
  bids: [{ price: 64000, quantity: 2 }, { price: 63999, quantity: 1 }],
  asks: [{ price: 64001, quantity: 1 }, { price: 64002, quantity: 2 }],
  depth_levels: 2,
}

const VIEWS: Array<{ id: ViewId; label: string }> = [
  { id: 'overview', label: 'OVERVIEW' },
  { id: 'money-flow', label: 'MONEY FLOW' },
  { id: 'order-book', label: 'ORDER BOOK' },
  { id: 'footprint', label: 'FOOTPRINT / DELTA / CVD' },
  { id: 'level2', label: 'LEVEL-2 DEPTH' },
  { id: 'oi-funding', label: 'OI / FUNDING / BASIS' },
  { id: 'options', label: 'OPTIONS' },
  { id: 'liquidations', label: 'LIQUIDATIONS' },
  { id: 'backtesting', label: 'BACKTESTING' },
]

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
      route = '/api/research/orderflow/footprint'
      init = {
        ...init, method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ price_tick: 1, bucket_seconds: 60, trades: SAMPLE_TRADES }),
      }
    } else if (view === 'level2') {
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
  }, [api, view, agentId, symbol])

  useEffect(() => {
    if (view === 'footprint' || view === 'level2') {
      setData(null)
      if (!sampleMode) {
        setState('idle')
        setError(
          view === 'footprint'
            ? 'No exchange trade stream is connected to this panel yet. Enable labelled sample input to test the calculation endpoint.'
            : 'No live Level-2 snapshot source is connected to this panel yet. Enable labelled sample input to test the calculation endpoint.'
        )
        return
      }
      void load()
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

      {(view === 'backtesting' || view === 'footprint' || view === 'level2') && (
        <div className="research-view-controls">
          {view === 'backtesting' && (
            <>
              <label>AGENT <input aria-label="Backtest agent" value={agentId} onChange={e => setAgentId(e.target.value)} /></label>
              <label>SYMBOL <input aria-label="Backtest symbol" value={symbol} onChange={e => setSymbol(e.target.value.toUpperCase())} /></label>
            </>
          )}
          {(view === 'footprint' || view === 'level2') && (
            <>
              <label>
                <input
                  type="checkbox"
                  aria-label="Use clearly labelled sample data"
                  checked={sampleMode}
                  onChange={e => setSampleMode(e.target.checked)}
                />
                USE LABELLED SAMPLE INPUT (NOT LIVE DATA)
              </label>
              <small>Until a verified exchange stream is connected, live mode is unavailable in this panel.</small>
            </>
          )}
        </div>
      )}

      <div className="research-view-actions">
        <button className="soft-btn" type="button" onClick={() => void load()} disabled={state === 'loading'}>
          {state === 'loading' ? 'LOADING…' : 'LOAD VIEW'}
        </button>
        <small>Research calculations only. No broker execution or autonomous trading.</small>
      </div>

      {error && <div role="alert">{error}</div>}
      {data && <pre data-testid="research-view-payload">{JSON.stringify(data, null, 2)}</pre>}
      {(view === 'footprint' || view === 'level2') && sampleMode && data && (
        <small>SAMPLE INPUT · Not a live exchange observation. Calculations demonstrate the research endpoint only.</small>
      )}
      {state === 'loading' && <div role="status">Loading research view…</div>}
    </section>
  )
}
