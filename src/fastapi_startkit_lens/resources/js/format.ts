import { config } from '@lens/config'
import { DEFAULT_DISPLAY, minuteIn, type TimeDisplay, timestampIn } from '@lens/timeDisplay'
import { reactive } from 'vue'

export const SLOW_MS = 300
export const SLOW_QUERY_MS = 100
export const SLOW_JOB_MS = 1000

const compactNumber = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 })
const groupedNumber = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })

const display = reactive<TimeDisplay>({ ...DEFAULT_DISPLAY, ...config.display })

export function applyTimeDisplay(next: TimeDisplay) {
    Object.assign(display, next)
}

const isSubMillisecond = (value: number) => value > 0 && value < 1

export function formatCount(value: number | null | undefined): string {
    return compactNumber.format(value ?? 0)
}

export function formatMs(value: number | null): string {
    if (value == null) return '—'
    return isSubMillisecond(value) ? '<1ms' : `${groupedNumber.format(value)}ms`
}

export function formatShortDuration(value: number | null): string {
    if (value == null) return '—'
    if (value >= 1000) return `${(value / 1000).toFixed(1)}s`
    return isSubMillisecond(value) ? '<1ms' : `${Math.round(value)}ms`
}

export function formatMinute(iso: string | undefined): string {
    if (!iso) return ''
    const date = new Date(parseTimestamp(iso))
    return Number.isNaN(date.getTime()) ? '' : minuteIn(date, display)
}

export function formatPrecise(value: number | null | undefined): string {
    return value == null ? '—' : `${value.toFixed(2)}ms`
}

export function formatSpanDuration(value: number): string {
    if (value >= 1000) return `${(value / 1000).toFixed(2)}s`
    if (value >= 1) return `${value.toFixed(2)}ms`
    return `${Math.round(value * 1000)}µs`
}

export function formatQueryMs(value: number | null | undefined): string {
    return value == null ? '—' : `${Number(value.toFixed(2))}ms`
}

export function formatTotalTime(value: number): string {
    if (value < 10) return formatQueryMs(value)
    return `${Number((value / 1000).toFixed(value >= 100 ? 1 : 2))}s`
}

export function formatPercent(part: number, whole: number, digits = 1): string {
    return whole ? `${((part / whole) * 100).toFixed(digits)}%` : '0%'
}

export function parseTimestamp(value: string): number {
    const iso = value.trim().replace(' ', 'T')
    const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso)
    return new Date(hasZone ? iso : `${iso}Z`).getTime()
}

export function formatTimestamp(value: string | null | undefined): string {
    if (!value) return '—'
    const date = new Date(parseTimestamp(value))
    return Number.isNaN(date.getTime()) ? value : timestampIn(date, display)
}

export function latencyClass(ms: number | null): string {
    return ms != null && ms >= SLOW_MS ? 'text-warn-fg' : ''
}

export function jobLatencyClass(ms: number | null): string {
    return ms != null && ms >= SLOW_JOB_MS ? 'text-warn-fg' : ''
}
