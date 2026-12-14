import { describe, expect, it } from 'vitest'

import { GROUP_QUESTIONS, questionsFor } from '@/features/agent/groupQuestions'

describe('Ask DealTrace questions by role', () => {
  it('gives each role its own questions', () => {
    expect(questionsFor(['compliance_officer'])).toBe(GROUP_QUESTIONS.compliance_officer)
    expect(questionsFor(['fi_manager'])).toBe(GROUP_QUESTIONS.fi_manager)
    expect(questionsFor(['auditor'])[0]).toMatch(/compare/)
  })

  it('uses the main role when a user has several, and a default with none', () => {
    expect(questionsFor(['fi_manager', 'compliance_officer'])).toBe(GROUP_QUESTIONS.compliance_officer)
    expect(questionsFor([]).length).toBeGreaterThan(0)
  })

  it('never uses the word fraud', () => {
    const all = Object.values(GROUP_QUESTIONS).flat().join(' ')
    expect(all).not.toMatch(/fraud|illegal/i)
  })
})
