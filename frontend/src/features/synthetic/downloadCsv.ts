import { FINDING_TYPE_LABELS } from '@/lib/catalog'
import { downloadCsv, toCsv, type CsvColumn } from '@/lib/csv'
import type { SyntheticJob, SyntheticJobResult } from '@/types'

type Row = SyntheticJobResult['per_detector'][number]

/** Downloads a finished job's results: one row per rule with injected, found, missed and false alarms. */
export function downloadSyntheticCsv(job: SyntheticJob, result: SyntheticJobResult): { count: number; filename: string } {
  const columns: CsvColumn<Row>[] = [
    { header: 'rule_key', value: (r) => r.rule_key },
    { header: 'finding_type', value: (r) => FINDING_TYPE_LABELS[r.detector] ?? r.detector },
    { header: 'injected', value: (r) => String(r.injected) },
    { header: 'detected', value: (r) => String(r.detected) },
    { header: 'true_positives', value: (r) => String(r.true_positives) },
    { header: 'false_positives', value: (r) => String(r.false_positives) },
    { header: 'false_negatives', value: (r) => String(r.false_negatives) },
  ]
  const filename = `dealtrace-synthetic-${job.id.slice(0, 8)}-seed${job.params.seed}.csv`
  downloadCsv(filename, toCsv(result.per_detector, columns))
  return { count: result.per_detector.length, filename }
}
