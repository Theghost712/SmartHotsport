// Display formats. Money is whole TZS (SDD 8.1); times are shown in East Africa Time.

const TZ = 'Africa/Dar_es_Salaam'

export function tzs(value: number | null | undefined): string {
  return 'TZS ' + Math.round(value ?? 0).toLocaleString('en-US')
}

export function num(value: number | null | undefined): string {
  return (value ?? 0).toLocaleString('en-US')
}

/** The English noun for a count: plural(1, 'router', 'routers') is "router". */
export function plural(value: number | null | undefined, one: string, many: string): string {
  return (value ?? 0) === 1 ? one : many
}

/** English count with the right noun: "1 router", "3 routers". */
export function count(value: number | null | undefined, one: string, many: string): string {
  return `${num(value)} ${plural(value, one, many)}`
}

/** A Date as the value of a datetime-local input, in the browser's own time zone. */
export function localInputValue(date: Date): string {
  const shifted = new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
  return shifted.toISOString().slice(0, 16)
}

export function when(iso: string | null | undefined): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('en-GB', {
    timeZone: TZ,
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function day(iso: string | null | undefined): string {
  if (!iso) return '—'
  return new Date(iso.length === 10 ? iso + 'T12:00:00Z' : iso).toLocaleDateString('en-GB', {
    timeZone: TZ,
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}

export function weekday(iso: string): string {
  return new Date(iso + 'T12:00:00Z').toLocaleDateString('en-GB', { timeZone: TZ, weekday: 'short' })
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—'
  const s = Math.max(0, Math.round(seconds))
  const d = Math.floor(s / 86400)
  const h = Math.floor((s % 86400) / 3600)
  const m = Math.floor((s % 3600) / 60)
  if (d) return h ? `${d} d ${h} h` : `${d} d`
  if (h) return m ? `${h} h ${m} min` : `${h} h`
  return `${m} min`
}

export function bytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'Unlimited'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let n = value
  let unit = 0
  while (n >= 1024 && unit < units.length - 1) {
    n /= 1024
    unit += 1
  }
  return `${n >= 10 || unit === 0 ? Math.round(n) : n.toFixed(1)} ${units[unit]}`
}

/** Voucher codes are printed in two groups for easier reading (vouchers.services.format_code). */
export function code(value: string): string {
  const half = Math.floor(value.length / 2)
  return `${value.slice(0, half)} ${value.slice(half)}`
}

export function isoDate(date: Date): string {
  return date.toLocaleDateString('en-CA', { timeZone: TZ })
}

export function daysAgo(n: number): string {
  const date = new Date()
  date.setDate(date.getDate() - n)
  return isoDate(date)
}
