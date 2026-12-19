/** Text formatting. Times are shown in the viewer's own timezone. */

export const LOCAL_TIMEZONE = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

export function formatMoney(value: string | number | null, currency: string): string {
  if (value === null) return '–'
  const amount = Number(value)
  return new Intl.NumberFormat(undefined, {
    style: 'currency',
    currency,
    minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
  }).format(amount)
}

/** Add amounts per currency. Different currencies are never mixed into one number. */
export function formatTotal(items: { amount: string | null; currency: string }[]): string {
  const totals = new Map<string, number>()
  for (const { amount, currency } of items) {
    if (amount !== null) totals.set(currency, (totals.get(currency) ?? 0) + Number(amount))
  }
  if (totals.size === 0) return '–'
  return [...totals].map(([currency, total]) => formatMoney(total.toFixed(2), currency)).join(' + ')
}

export function formatNumber(value: string | number): string {
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 }).format(Number(value))
}

/** Dates without a time must not shift by a day, so they are read as local midnight. */
function toDate(value: string): Date {
  return new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00` : value)
}

export function formatDate(value: string | null): string {
  return value ? toDate(value).toLocaleDateString(undefined, { dateStyle: 'medium' }) : '–'
}

export function formatDateTime(value: string | null): string {
  return value ? toDate(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '–'
}

export function formatTime(value: string): string {
  return toDate(value).toLocaleTimeString(undefined, { timeStyle: 'short' })
}

export function formatDay(value: string): string {
  return toDate(value).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['day', 86_400],
  ['hour', 3600],
  ['minute', 60],
]

export function formatRelative(value: string | null): string {
  if (!value) return 'never'
  const seconds = (toDate(value).getTime() - Date.now()) / 1000
  if (Math.abs(seconds) > 30 * 86_400) return formatDate(value)
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) {
      return new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' }).format(Math.round(seconds / size), unit)
    }
  }
  return 'just now'
}

export function isPast(value: string | null): boolean {
  return value !== null && toDate(value).getTime() < Date.now()
}

/** "deal.stage_changed" becomes "Deal stage changed". */
export function formatLabel(value: string | null): string {
  if (!value) return '–'
  const text = value.replace(/[._]/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** "LeadIntelligenceAgent" becomes "Lead Intelligence", "lead_intake" becomes "Lead intake". */
export function formatAgent(value: string): string {
  return value.includes('_') ? formatLabel(value) : value.replace(/Agent$/, '').replace(/([a-z])([A-Z])/g, '$1 $2')
}

export function fullName(person: { first_name: string; last_name: string }): string {
  return `${person.first_name} ${person.last_name}`
}

/** ISO time to the value of a datetime-local input. */
export function toLocalInput(value: string): string {
  const date = new Date(value)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

/** The value of a datetime-local input to ISO time, which always carries an offset. */
export function fromLocalInput(value: string): string {
  return new Date(value).toISOString()
}

/** "3 contacts deleted, 1 kept." */
export function formatBulk({ processed, skipped }: { processed: number; skipped: number }, text: string): string {
  return `${processed} ${text}${skipped > 0 ? `, ${skipped} skipped` : ''}.`
}
