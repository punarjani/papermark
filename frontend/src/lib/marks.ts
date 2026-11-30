/**
 * Decimal-safe arithmetic for marks shown in the UI. Values are handled as integer hundredths,
 * so 0.1 + 0.2 style float errors never appear. These are display previews only: the API
 * computes and validates every authoritative total.
 */

const MARKS = /^\d{1,4}(\.\d{1,2})?$/

/** Hundredths for a valid mark string ("12.5" → 1250), or null if it is not a valid mark. */
export function toCents(value: string | number | null | undefined): number | null {
  if (value === null || value === undefined) return null
  const text = String(value).trim()
  if (!MARKS.test(text)) return null
  const [whole, fraction = ''] = text.split('.')
  return Number(whole) * 100 + Number((fraction + '00').slice(0, 2))
}

export function formatCents(cents: number): string {
  const sign = cents < 0 ? '-' : ''
  const abs = Math.abs(cents)
  const whole = Math.floor(abs / 100)
  const fraction = abs % 100
  return fraction === 0 ? `${sign}${whole}` : `${sign}${whole}.${String(fraction).padStart(2, '0').replace(/0$/, '')}`
}

/** "12.50" → "12.5", "30.00" → "30" (for display). */
export function formatMarks(value: string | null | undefined): string {
  const cents = toCents(value)
  return cents === null ? (value ?? '—') : formatCents(cents)
}

export function sumCents(values: Array<string | number | null | undefined>): number {
  return values.reduce<number>((total, v) => total + (toCents(v) ?? 0), 0)
}

export function isMultipleOf(valueCents: number, stepCents: number): boolean {
  return stepCents > 0 && valueCents % stepCents === 0
}
