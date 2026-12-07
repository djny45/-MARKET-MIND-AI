import { useCallback, useEffect, useMemo, useState } from 'react'
import { apiFetch } from './apiClient'

type Skill = {
  id: string
  description: string
  available: boolean
  path: string
  mode: string
  requires_external_tools: boolean
}
type SkillDetail = Skill & {
  content?: string
  broker_execution?: boolean
}
type IntegrityReport = {
  catalog_skills: number
  reference_skills: number
  workers: number
  total_issues: number
}

type Props = { api: string }

export default function SkillLibraryPanel({ api }: Props) {
  const [skills, setSkills] = useState<Skill[]>([])
  const [integrity, setIntegrity] = useState<IntegrityReport | null>(null)
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState('all')
  const [selected, setSelected] = useState<SkillDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [detailLoading, setDetailLoading] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const response = await apiFetch(`${api}/api/skills`, { credentials: 'include' })
      const body = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(body.detail || `Skill catalogue failed (${response.status})`)
      setSkills(Array.isArray(body.skills) ? body.skills : [])
      // Integrity is a separate read-only audit; its absence must not hide
      // the catalog itself.
      try {
        const auditResponse = await apiFetch(`${api}/api/skills/integrity`, { credentials: 'include' })
        if (auditResponse.ok) setIntegrity(await auditResponse.json() as IntegrityReport)
        else setIntegrity(null)
      } catch {
        setIntegrity(null)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Skill catalogue unavailable')
    } finally {
      setLoading(false)
    }
  }, [api])

  useEffect(() => { void load() }, [load])

  const filtered = useMemo(() => skills.filter(skill => {
    const text = `${skill.id} ${skill.description} ${skill.mode} ${skill.path}`.toLowerCase()
    return text.includes(query.toLowerCase()) && (mode === 'all' || skill.mode === mode)
  }), [skills, query, mode])

  const openSkill = async (skill: Skill) => {
    setDetailLoading(true)
    setSelected({ ...skill })
    try {
      const response = await apiFetch(`${api}/api/skills/${encodeURIComponent(skill.id)}`, { credentials: 'include' })
      const body = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(body.detail || `Could not load ${skill.id}`)
      setSelected({ ...skill, ...body })
    } catch (err) {
      setSelected({ ...skill, content: err instanceof Error ? err.message : 'Skill detail unavailable' })
    } finally {
      setDetailLoading(false)
    }
  }

  const modes = useMemo(() => Array.from(new Set(skills.map(skill => skill.mode).filter(Boolean))).sort(), [skills])

  return (
    <section className="overview-area skill-library" aria-label="Research skill library">
      <div className="overview-heading">
        <div>
          <span className="eyebrow">MARKET-MIND-AI / RESEARCH PLAYBOOKS</span>
          <h1>Complete skill library</h1>
          <p>Browse every allowlisted skill, inspect its source instructions and see its permitted operating mode.</p>
        </div>
        <button className="soft-btn" onClick={() => void load()} disabled={loading}>
          {loading ? 'LOADING…' : 'REFRESH LIBRARY'}
        </button>
      </div>

      <div className="overview-status">
        <span>{skills.length} REGISTERED SKILLS</span>
        <span>{skills.filter(skill => skill.available).length} AVAILABLE</span>
        {integrity ? <span>{integrity.workers} WORKER TEMPLATES</span> : null}
        {integrity ? (
          <span>{integrity.total_issues === 0 ? 'INTEGRITY CLEAN' : `${integrity.total_issues} INTEGRITY ISSUES`}</span>
        ) : (
          <span>INTEGRITY UNAVAILABLE</span>
        )}
        <span>ALLOWLISTED CONTENT ONLY</span>
        <span>BROKER EXECUTION DISABLED</span>
      </div>

      {error && <p className="news-error" role="alert">{error}</p>}

      <div className="overview-columns">
        <section className="overview-panel">
          <div className="overview-panel-head">
            <div><b>SKILL CATALOGUE</b><small>{filtered.length} matching entries</small></div>
          </div>
          <div className="searchbox">
            <input aria-label="Search skills" placeholder="Search name, description or mode…" value={query} onChange={event => setQuery(event.target.value)} />
          </div>
          <label className="skill-filter-label">FILTER BY MODE</label>
          <select className="skill-mode-filter" value={mode} onChange={event => setMode(event.target.value)}>
            <option value="all">All modes</option>
            {modes.map(item => <option key={item} value={item}>{item.replace(/_/g, ' ')}</option>)}
          </select>
          <div className="skill-library-list">
            {filtered.map(skill => (
              <button className={selected?.id === skill.id ? 'skill-library-item selected' : 'skill-library-item'} key={skill.id} onClick={() => void openSkill(skill)}>
                <span><b>{skill.id}</b><small>{skill.description}</small><small>{skill.mode.replace(/_/g, ' ')} · {skill.requires_external_tools ? 'external tools required' : 'self-contained'}</small></span>
                <span className={skill.available ? 'status-ok' : 'status-off'}>{skill.available ? 'AVAILABLE' : 'MISSING'}</span>
              </button>
            ))}
            {!loading && filtered.length === 0 && <p className="research-note">No skills match this search.</p>}
          </div>
        </section>

        <section className="overview-panel skill-detail">
          <div className="overview-panel-head"><div><b>SKILL DETAILS</b><small>{selected?.id || 'Select a skill from the catalogue'}</small></div></div>
          {!selected && <p className="research-note">Select any registered skill to load its complete instructions from the backend allowlist.</p>}
          {selected && <>
            <h2>{selected.id}</h2>
            <p>{selected.description}</p>
            <div className="overview-status">
              <span>{selected.mode?.replace(/_/g, ' ')}</span>
              <span>{selected.requires_external_tools ? 'EXTERNAL TOOLS REQUIRED' : 'NO EXTERNAL TOOLS REQUIRED'}</span>
              <span>BROKER EXECUTION {selected.broker_execution === false ? 'FALSE' : 'DISABLED'}</span>
            </div>
            {detailLoading ? <p className="research-note">Loading full skill instructions…</p> :
              <details open>
                <summary>FULL SKILL INSTRUCTIONS</summary>
                <pre className="skill-content">{selected.content || 'No skill content returned.'}</pre>
              </details>}
          </>}
        </section>
      </div>
      <p className="overview-disclaimer">The catalogue exposes registered, allowlisted research and engineering guidance. Vendored reference files that are not registered are not presented as active skills. Skill content does not enable autonomous financial execution.</p>
    </section>
  )
}
