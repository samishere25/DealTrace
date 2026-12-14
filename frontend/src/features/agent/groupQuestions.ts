/**
 * One-click questions for Ask DealTrace, the group assistant, by role. A user with several roles gets the questions of
 * the first role in this order (the same order the backend uses to name a user's main role).
 */

const ORDER = ['admin', 'compliance_officer', 'legal_reviewer', 'auditor', 'fi_manager'] as const

export const GROUP_QUESTIONS: Record<(typeof ORDER)[number], readonly string[]> = {
  compliance_officer: [
    'What should I review first today?',
    'What is assigned to me?',
    'Which rooftop has the most refund exposure?',
    'Show the escalated findings.',
  ],
  legal_reviewer: [
    'What has been escalated to me?',
    'Which rules have the most open findings?',
    'Show the critical and high findings that are open.',
    'What does the law say about add-ons a buyer cannot benefit from?',
  ],
  auditor: [
    'How do this period’s numbers compare with the last?',
    'Show the findings that were resolved.',
    'Which deals carry the highest risk?',
    'Show the dismissed findings.',
  ],
  fi_manager: [
    'Which of my deals have open findings?',
    'What should I fix before the next deal is signed?',
    'What is the most common issue at my rooftop?',
  ],
  admin: [
    'Give me a summary of the group.',
    'Which rooftop has the most open findings?',
    'How do this period’s numbers compare with the last?',
  ],
}

const DEFAULT: readonly string[] = ['Give me a summary of the group.', 'Show the open findings with the most refund exposure.']

export function questionsFor(roles: readonly string[]): readonly string[] {
  const role = ORDER.find((r) => roles.includes(r))
  return role ? GROUP_QUESTIONS[role] : DEFAULT
}
