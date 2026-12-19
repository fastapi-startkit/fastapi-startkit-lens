import type { Entry } from '@lens/types'

export function entrySql(entry: Entry): string | null {
    const sql = entry.type === 'query' ? entry.content.sql : null
    return typeof sql === 'string' && sql.trim() ? sql : null
}

export function entryContentJson(entry: Entry): string {
    const shownAsSql = entrySql(entry) !== null
    const content = Object.fromEntries(Object.entries(entry.content).filter(([key]) => !(shownAsSql && key === 'sql')))
    return JSON.stringify(content, null, 2)
}
