import { describe, expect, it } from 'vitest'

import { reasonText } from '@/features/inbox/reasons'

describe('reasonText', () => {
  it('explains the validation chain codes', () => {
    expect(reasonText('auto:needs_new_check (the data model has no lease field.)')).toBe(
      'Closed automatically: DealTrace has no check that can test this yet. The data model has no lease field.',
    )
    expect(reasonText('auto:quote_mismatch (§1784.31(f)(E) not found in CIV-1784.31)')).toBe(
      'Closed automatically: the quoted law text was not found in the stored law. §1784.31(f)(E) not found in CIV-1784.31',
    )
    expect(reasonText('auto:superseded')).toBe('Closed automatically: a newer draft of the same rule replaced it.')
    expect(reasonText('auto:something_new')).toBe('Closed automatically: something new.')
  })

  it('keeps a reviewer sentence and handles no reason', () => {
    expect(reasonText('Duplicates active gold card CA.CARS.LOWER_PAYMENT_WARNING; no tests')).toBe(
      'Reviewer: Duplicates active gold card CA.CARS.LOWER_PAYMENT_WARNING; no tests',
    )
    expect([reasonText(null), reasonText('  ')]).toEqual(['', ''])
  })
})
