import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import { clickTab, json, setupApp } from './helpers'

const skills = [
  { id: 'trader-risk', description: 'Risk research', available: true, path: '.agents/skills/day-trader-skill/trader-risk/SKILL.md', mode: 'research_and_paper_only', requires_external_tools: false },
]

describe('Skill library integrity', () => {
  it('shows the read-only catalog/worker integrity audit', async () => {
    const { user, calls } = setupApp({
      'GET /api/skills': () => json({ skills }),
      'GET /api/skills/integrity': () => json({
        catalog_skills: 326,
        reference_skills: 89,
        workers: 550,
        total_issues: 0,
        brokerage_execution: false,
      }),
    })
    await clickTab(user, 'SKILL LIBRARY')

    expect(await screen.findByText('INTEGRITY CLEAN')).toBeInTheDocument()
    expect(screen.getByText('550 WORKER TEMPLATES')).toBeInTheDocument()
    expect(calls.some(call => call.url.endsWith('/api/skills/integrity'))).toBe(true)
  })
})
