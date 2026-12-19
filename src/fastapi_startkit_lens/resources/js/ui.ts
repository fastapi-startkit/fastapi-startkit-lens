import type { StatusClass } from '@lens/types'

export type Range = '1H' | '24H' | '7D' | '14D' | '30D'

export const RANGES: { value: Range; label: string }[] = (['1H', '24H', '7D', '14D', '30D'] as const).map((value) => ({ value, label: value }))

export const RANGE_LABELS: Record<Range, string> = {
    '1H': 'Last hour',
    '24H': 'Last 24 hours',
    '7D': 'Last 7 days',
    '14D': 'Last 14 days',
    '30D': 'Last 30 days',
}

export const RANGE_MS: Record<Range, number> = {
    '1H': 3_600_000,
    '24H': 86_400_000,
    '7D': 7 * 86_400_000,
    '14D': 14 * 86_400_000,
    '30D': 30 * 86_400_000,
}

export const CARD = 'flex min-w-0 flex-col gap-5 rounded-[14px] border border-line bg-surface p-6 shadow-[0_1px_2px_var(--color-shadow)]'
export const PANEL = 'min-w-0 rounded-[14px] border border-line bg-surface shadow-[0_1px_2px_var(--color-shadow)]'
export const CARD_LABEL = 'font-mono text-[11px] tracking-[0.08em] text-muted'
export const HEADLINE = 'text-[28px]/tight font-medium tracking-[-0.02em] tabular-nums'
export const STAT = 'text-[22px]/tight font-medium tracking-[-0.01em] tabular-nums'
export const LEGEND = 'flex items-center gap-1.5 font-mono text-[11px] tracking-[0.06em]'
export const LEGEND_MARK = 'h-2.5 w-[3px] rounded-full'
export const SECTION_TITLE = 'text-lg font-semibold'
export const BUTTON =
    'inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-line bg-surface px-3 text-[13px] font-medium text-fg-2 hover:text-fg focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50'
export const PRIMARY_BUTTON =
    'inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg bg-fg px-3 text-[13px] font-medium text-bg hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50'
export const CHIP = 'rounded border border-line px-1.5 py-px font-mono text-[10px] tracking-[0.06em] text-muted uppercase'
export const EMPTY = 'py-6 text-center text-[13px] text-muted'
export const ERROR_BANNER = 'rounded-[10px] bg-danger-soft px-4 py-3 text-[13px] text-danger-fg'

export const SETTINGS_ICON =
    'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z'

export const METHOD_CLASSES: Record<string, string> = {
    POST: 'text-method-post',
    DELETE: 'text-method-delete',
}

export const SQL_VERB_CLASSES: Record<string, string> = {
    SELECT: 'text-link',
    INSERT: 'text-method-post',
    UPDATE: 'text-warn-fg',
    DELETE: 'text-method-delete',
}

export const HEALTH_CLASSES = {
    healthy: 'bg-success-soft text-success-fg',
    watch: 'bg-warn-soft text-warn-fg',
    failing: 'bg-danger-soft text-danger-fg',
} as const

export const STATUS_CLASSES: Record<StatusClass, string> = {
    ok: 'text-success-fg',
    client_error: 'text-warn-fg',
    server_error: 'text-danger-fg',
}

export const STATUS_BADGE_CLASSES: Record<StatusClass, string> = {
    ok: 'bg-success-soft text-success-fg',
    client_error: 'bg-warn-soft text-warn-fg',
    server_error: 'bg-danger-soft text-danger-fg',
}

export function statusClass(status: number | null | undefined): StatusClass {
    if (status != null && status >= 500) return 'server_error'
    if (status != null && status >= 400) return 'client_error'
    return 'ok'
}
