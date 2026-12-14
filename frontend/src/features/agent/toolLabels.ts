/** Friendly names for the assistants' read-only tools (backend app/assistant/tools.py and group_tools.py). */
const LABELS: Record<string, string> = {
  get_deal: 'Deal record',
  get_timeline: 'Timeline',
  get_diff: 'Version diff',
  get_findings: 'Findings',
  get_finding_evidence: 'Finding evidence',
  get_benefit_checks: 'Benefit checks',
  lookup_rule: 'Rule lookup',
  get_rule_citations: 'Rule citations',
  search_law_sections: 'Law search',
  get_overview: 'Dashboard numbers',
  search_findings: 'Findings search',
  my_work: 'Your queue',
  get_deal_summary: 'Deal record',
  get_finding: 'Finding evidence',
}

export function toolLabel(name: string): string {
  return LABELS[name] ?? name.replace(/_/g, ' ')
}

export function formatLatency(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`
}
