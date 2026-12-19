export type PruneFrequency = 'hourly' | 'daily' | 'weekly'

export interface PruneDraft {
    enabled: boolean
    hours: number
    frequency: PruneFrequency
    keep_exceptions: boolean
}

export const RETENTION_OPTIONS: { value: string; label: string }[] = [
    { value: '24', label: '24 hours' },
    { value: '48', label: '48 hours' },
    { value: '168', label: '7 days' },
]

export const FREQUENCY_OPTIONS: { value: PruneFrequency; label: string }[] = [
    { value: 'hourly', label: 'Hourly' },
    { value: 'daily', label: 'Daily 03:00' },
    { value: 'weekly', label: 'Weekly · Sun 03:00' },
]

export const DELETE_CONFIRMATION = 'delete'

const SCHEDULED_HOUR = 3
const SUNDAY = 0
const HOUR_MS = 3_600_000

const CRONS: Record<PruneFrequency, string> = {
    hourly: '0 * * * *',
    daily: `0 ${SCHEDULED_HOUR} * * *`,
    weekly: `0 ${SCHEDULED_HOUR} * * 0`,
}

export function pruneCommand(draft: PruneDraft): string {
    return `lens:prune --hours=${draft.hours}${draft.keep_exceptions ? ' --keep-exceptions' : ''}`
}

export function pruneCron(frequency: PruneFrequency): string {
    return CRONS[frequency]
}

function isDue(frequency: PruneFrequency, moment: Date): boolean {
    if (frequency === 'hourly') return true
    if (moment.getUTCHours() !== SCHEDULED_HOUR) return false
    return frequency === 'daily' || moment.getUTCDay() === SUNDAY
}

export function nextPruneRun(draft: PruneDraft, now: Date): Date | null {
    if (!draft.enabled) return null
    let candidate = Math.floor(now.getTime() / HOUR_MS) * HOUR_MS + HOUR_MS
    while (!isDue(draft.frequency, new Date(candidate))) candidate += HOUR_MS
    return new Date(candidate)
}

export function canConfirmDelete(typed: string): boolean {
    return typed.trim() === DELETE_CONFIRMATION
}

export function formatBytes(bytes: number): string {
    const units = ['B', 'KB', 'MB', 'GB', 'TB']
    let value = bytes
    let unit = 0
    while (value >= 1024 && unit < units.length - 1) {
        value /= 1024
        unit += 1
    }
    return unit === 0 ? `${value} B` : `${value.toFixed(1)} ${units[unit]}`
}

export function isSettingsShortcut(
    event: { key: string; metaKey: boolean; ctrlKey: boolean; altKey: boolean },
    typing: boolean,
): boolean {
    return event.key === ',' && !event.metaKey && !event.ctrlKey && !event.altKey && !typing
}
