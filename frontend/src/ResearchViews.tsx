import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from './apiClient'

type JsonObject = Record<string, unknown>
type ViewId = 'overview' | 'money-flow' | 'order-book' | 'footprint' | 'level2' | 'oi-funding' | 'options' | 'liquidations' | 'backtesting'
type Props = { api: string }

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

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    setData(null)
    const routes: Partial<Record<ViewId, string>> = {
      overview: '/api/intelligence/board',
      'money-flow': '/api/intelligence/order-flow',
      'order-book': '/api/intelligence/order-book/replay',
      'oi-funding': '/api/intelligence/okx/derivatives',
      options: '/api/intelligence/deribit/options',
      liquidations: '/api/intelligence/liquidations',
      backtesting: `/api/paper/backtest/run?agent_id=${encodeURIComponent(agentId)}&symbol=${encodeURIComponent(symbol)}`,
    }

    try {
      if (view === 'footprint' || view === 'level2') {
        const params = new URLSearchParams({
          symbol,
          market_group: 'crypto',
          depth_levels: '20',
          heatmap_bins: '12',
          price_tick: '0.5',
        })
        const snapshotResponse = await apiFetch(`${api}/api/research/liquidity/snapshot?${params.toString()}`)
        const snapshot = await snapshotResponse.json().catch(() => ({}))
        if (!snapshotResponse.ok) {
          throw new Error(snapshot.detail || `Liquidity request failed (${snapshotResponse.status})`)
        }

        if (view === 'footprint') {
          const trades = snapshot?.trades?.recent
          if (!Array.isArray(trades) || trades.length === 0) {
            throw new Error('No verified exchange trade prints are available for this symbol.')
          }
          const response = await apiFetch(`${api}/api/research/orderflow/footprint`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ price_tick: 0.5, bucket_seconds: 60, trades }),
          })
          const body = await response.json().catch(() => ({}))
          if (!response.ok) throw new Error(body.detail || `Footprint request failed (${response.status})`)
          setData({
            ...body,
            provenance: {
              trade_source: snapshot?.trades?.source,
              trade_status: snapshot?.trades?.status,
              first_timestamp: snapshot?.trades?.summary?.first_timestamp,
              last_timestamp: snapshot?.trades?.summary?.last_timestamp,
            },
          } as JsonObject)
        } else {
          const depth = snapshot?.depth
          if (!depth || !Array.isArray(depth.bids) || !Array.isArray(depth.asks) || !depth.bids.length || !depth.asks.length) {
            throw new Error('No verified order-book levels are available for this symbol.')
          }
          const response = await apiFetch(`${api}/api/research/orderflow/book-imbalance`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ bids: depth.bids, asks: depth.asks, depth_levels: 20 }),
          })
          const body = await response.json().catch(() => ({}))
          if (!response.ok) throw new Error(body.detail || `Depth request failed (${response.status})`)
          setData({
            ...body,
            provenance: {
              depth_source: depth.source,
              depth_status: depth.status,
              retrieved_at: depth.retrieved_at,
            },
          } as JsonObject)
        }
        setState('idle')
        return
      }

      const response = await apiFetch(`${api}${routes[view] || ''}`)
      const body = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`)
      setData(body as JsonObject)
      setState('idle')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Research view unavailable')
      setData(null)
      setState('error')
    }
  }, [api, view, agentId, symbol])

  useEffect(() => { void load() }, [load])

  return (
    <section className="research-views" aria-label="Market structure research views">
      <div className="research-views-head">
        <b>RESEARCH VIEWS</b>
        <div className="research-view-tabs" role="tablist">
          {VIEWS.map(item => (
            <button key={item.id} type="button" role="tab" aria-selected={view === item.id}
              className={view === item.id ? 'active' : ''}
              onClick={() => { setView(item.id); setData(null); setError('') }}>
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {(view === 'backtesting' || view === 'footprint' || view === 'level2') && (
        <div className="research-view-controls">
          {view === 'backtesting' && (
            <label>AGENT <input aria-label="Backtest agent" value={agentId} onChange={e => setAgentId(e.target.value)} /></label>
          )}
          <label>
            {view === 'backtesting' ? 'SYMBOL' : 'LIQUIDITY SYMBOL'}
            <input
              aria-label={view === 'backtesting' ? 'Backtest symbol' : 'Liquidity symbol'}
              value={symbol}
              onChange={e => setSymbol(e.target.value.toUpperCase())}
            />
          </label>
          {(view === 'footprint' || view === 'level2') && (
            <small>Uses only verified backend trade/depth observations. No sample input is available.</small>
          )}
        </div>
      )}

      <div className="research-view-actions">
        <button type="button" className="soft-btn" onClick={() => void load()} disabled={state === 'loading'}>
          {state === 'loading' ? 'LOADING…' : 'LOAD VIEW'}
        </button>
        <small>Research calculations only. No broker execution or autonomous trading.</small>
      </div>

      {error && <p className="news-error" role="alert">{error}</p>}
      {data && (
        <div className="research-view-result">
          <pre data-testid="research-view-payload">{JSON.stringify(data, null, 2)}</pre>
          <p className="research-note">
            Source, event timestamps and status labels are preserved in the payload.
            Historical and derived values are never presented as live quotes.
          </p>
        </div>
      )}
      {state === 'loading' && <div role="status">Loading research view…</div>}
    </section>
  )
}
