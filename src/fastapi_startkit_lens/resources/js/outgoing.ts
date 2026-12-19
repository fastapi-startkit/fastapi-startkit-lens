import { formatShortDuration } from '@lens/format'
import { jobPath, requestPath } from '@lens/router'
import type { OutgoingContent, OutgoingTiming, OutgoingTrigger } from '@lens/types'

const REDACTED = /\[redacted\]/g
const DISPLAY_MASK = '••••'
const CURL_SKIPPED_HEADERS = new Set(['host', 'content-length', 'accept-encoding', 'connection'])
const DOMINANT_SHARE = 0.5

export type TimingPhase = keyof Omit<OutgoingTiming, 'reused'>

export const TIMING_PHASES: { key: TimingPhase; label: string; swatch: string }[] = [
    { key: 'dns', label: 'DNS', swatch: 'bg-faint' },
    { key: 'connect', label: 'CONNECT', swatch: 'bg-span-query-line' },
    { key: 'tls', label: 'TLS', swatch: 'bg-time-db' },
    { key: 'waiting', label: 'WAITING', swatch: 'bg-time-app' },
    { key: 'download', label: 'DOWNLOAD', swatch: 'bg-success' },
]

const PHASE_PHRASES: Record<TimingPhase, string> = {
    dns: 'resolving the host name',
    connect: 'opening the connection',
    tls: 'negotiating TLS',
    waiting: 'waiting for the server to respond',
    download: 'downloading the response',
}

export function masked(value: string): string {
    return value.replace(REDACTED, DISPLAY_MASK)
}

export function formatBytes(value: number | null | undefined): string {
    if (value == null) return '—'
    if (value < 1024) return `${value} B`
    if (value < 1024 * 1024) return `${(value / 1024).toFixed(value < 10 * 1024 ? 1 : 0)} KB`
    return `${(value / (1024 * 1024)).toFixed(1)} MB`
}

export function bodyText(body: unknown): string {
    if (body == null) return ''
    return masked(typeof body === 'string' ? body : JSON.stringify(body, null, 2))
}

const shellQuoted = (value: string) => `'${value.replace(/'/g, `'\\''`)}'`

export function curlCommand(call: OutgoingContent): string {
    const parts = [`curl -X ${call.method} ${shellQuoted(masked(call.url))}`]
    for (const [name, value] of Object.entries(call.request_headers ?? {})) {
        if (!CURL_SKIPPED_HEADERS.has(name.toLowerCase())) parts.push(`-H ${shellQuoted(`${name}: ${masked(String(value))}`)}`)
    }
    const body = call.request_body
    if (body != null && !call.request_body_skipped) parts.push(`--data-raw ${shellQuoted(masked(typeof body === 'string' ? body : JSON.stringify(body)))}`)
    return parts.join(' \\\n  ')
}

export function timingSegments(timing: OutgoingTiming | null, totalMs: number): { key: TimingPhase; label: string; swatch: string; ms: number; share: number }[] {
    if (!timing) return []
    const measured = TIMING_PHASES.map((phase) => ({ ...phase, ms: timing[phase.key] ?? 0 })).filter((phase) => phase.ms > 0)
    const total = Math.max(totalMs, measured.reduce((sum, phase) => sum + phase.ms, 0), 1)
    return measured.map((phase) => ({ ...phase, share: phase.ms / total }))
}

export function timingSummary(timing: OutgoingTiming | null, totalMs: number): string {
    if (!timing) return 'Connection phases were not traced for this call, so only the total duration is known.'
    const segments = timingSegments(timing, totalMs)
    const dominant = [...segments].sort((a, b) => b.ms - a.ms)[0]
    const reuse = timing.reused ? ' The connection was reused, so there was no connect or TLS cost.' : ''
    if (!dominant) return `The call finished in ${formatShortDuration(totalMs)}.${reuse}`
    const share = Math.round(dominant.share * 100)
    const lead = dominant.share >= DOMINANT_SHARE ? 'Most of the time' : 'The largest share of the time'
    return `${lead} (${formatShortDuration(dominant.ms)}, ${share}%) was spent ${PHASE_PHRASES[dominant.key]}.${reuse}`
}

export function triggerKind(trigger: OutgoingTrigger | null): string {
    return trigger ? trigger.type.toUpperCase() : 'UNLINKED'
}

export function triggerLabel(trigger: OutgoingTrigger | null): string {
    if (!trigger) return 'No request or job'
    const attempt = trigger.attempt != null && trigger.max_attempts != null && trigger.max_attempts > 1 ? ` #${trigger.attempt}` : ''
    return `${trigger.name ?? trigger.type}${attempt}`
}

export function triggerPath(trigger: OutgoingTrigger | null): string | null {
    if (!trigger) return null
    return trigger.type === 'request' ? requestPath(trigger.uuid) : jobPath(trigger.uuid)
}
