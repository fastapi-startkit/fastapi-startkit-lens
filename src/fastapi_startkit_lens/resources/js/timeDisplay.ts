export type Clock = '12h' | '24h'

export interface TimeDisplay {
    timezone: string
    clock: Clock
}

export const BROWSER_TIMEZONE = 'browser'

export const DEFAULT_DISPLAY: TimeDisplay = { timezone: BROWSER_TIMEZONE, clock: '24h' }

export const UTC_DISPLAY: TimeDisplay = { timezone: 'UTC', clock: '24h' }

export const CLOCK_OPTIONS: { value: Clock; label: string }[] = [
    { value: '12h', label: '12-hour (AM/PM)' },
    { value: '24h', label: '24-hour' },
]

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

type Parts = Record<Intl.DateTimeFormatPartTypes, string>

export function browserTimeZone(): string {
    return new Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
}

export function resolveTimeZone(name: string | undefined): string {
    const zone = !name || name === BROWSER_TIMEZONE ? browserTimeZone() : name
    try {
        return new Intl.DateTimeFormat('en-US', { timeZone: zone }).resolvedOptions().timeZone
    } catch {
        return 'UTC'
    }
}

const formatters = new Map<string, Intl.DateTimeFormat>()

function formatter(timeZone: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
    const key = `${timeZone}|${JSON.stringify(options)}`
    let cached = formatters.get(key)
    if (!cached) {
        cached = new Intl.DateTimeFormat('en-US', { timeZone, ...options })
        formatters.set(key, cached)
    }
    return cached
}

function parts(date: Date, display: TimeDisplay): Parts {
    const twelveHour = display.clock === '12h'
    const format = formatter(resolveTimeZone(display.timezone), {
        weekday: 'short',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: twelveHour ? 'numeric' : '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hourCycle: twelveHour ? 'h12' : 'h23',
        timeZoneName: 'short',
    })
    return Object.fromEntries(format.formatToParts(date).map((part) => [part.type, part.value])) as Parts
}

function time(t: Parts, display: TimeDisplay, seconds: string | null): string {
    const clock = seconds == null ? `${t.hour}:${t.minute}` : `${t.hour}:${t.minute}:${seconds}`
    return display.clock === '12h' ? `${clock} ${t.dayPeriod}` : clock
}

const shortDate = (t: Parts) => `${Number(t.day)} ${MONTHS[Number(t.month) - 1]}`

export function minuteIn(date: Date, display: TimeDisplay): string {
    const t = parts(date, display)
    return `${shortDate(t)} ${time(t, display, null)} ${t.timeZoneName}`
}

export function timestampIn(date: Date, display: TimeDisplay): string {
    const t = parts(date, display)
    return `${shortDate(t)} ${t.year}, ${time(t, display, t.second)} ${t.timeZoneName}`
}

export function zoneIn(date: Date, display: TimeDisplay): string {
    return parts(date, display).timeZoneName
}

export function runIn(date: Date, display: TimeDisplay): string {
    const t = parts(date, display)
    return `${t.weekday} ${shortDate(t)} ${time(t, display, null)} ${t.timeZoneName}`
}

export function recordedIn(date: Date, display: TimeDisplay): string {
    const t = parts(date, display)
    return `${t.year}-${t.month}-${t.day} ${time(t, display, t.second)} ${t.timeZoneName}`
}

export function utcOffset(timeZone: string, date: Date): string {
    const offset = formatter(timeZone, { timeZoneName: 'longOffset' })
        .formatToParts(date)
        .find((part) => part.type === 'timeZoneName')?.value
    const match = offset?.match(/GMT([+-])(\d{2}):(\d{2})/)
    if (!match) return 'UTC+0'
    const [, sign, hours, minutes] = match
    return `UTC${sign}${Number(hours)}${minutes === '00' ? '' : `:${minutes}`}`
}

export function zoneLabel(timeZone: string, date: Date): string {
    const abbreviation = zoneIn(date, { timezone: timeZone, clock: '24h' })
    const offset = utcOffset(timeZone, date)
    return abbreviation.startsWith('GMT') && abbreviation !== 'GMT'
        ? `${timeZone} (${offset})`
        : `${timeZone} (${abbreviation}, ${offset})`
}

export function timezoneOptions(date: Date, supported: string[]): { value: string; label: string }[] {
    const zones = supported.includes('UTC') ? supported : ['UTC', ...supported]
    return [
        { value: BROWSER_TIMEZONE, label: `Browser · ${zoneLabel(browserTimeZone(), date)}` },
        ...zones.map((zone) => ({ value: zone, label: zoneLabel(zone, date) })),
    ]
}
