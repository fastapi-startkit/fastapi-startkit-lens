import type { AttemptSpan, Span, TimedQuery } from '@lens/types'

export function spanTitle(span: Span, query: TimedQuery | null): string {
    const kind = span.kind.replace('_', ' ').toUpperCase()
    return query?.connection ? `${kind} · ${query.connection}` : kind
}

export function spanSource(span: Span, query: TimedQuery | null): string {
    if (query?.connection) return query.connection
    if (span.kind === 'query') return '—'
    return span.label || '—'
}

export function bindingsText(bindings: unknown): string | null {
    if (bindings == null) return null
    if (Array.isArray(bindings) && bindings.length === 0) return null
    if (typeof bindings === 'object' && !Array.isArray(bindings) && Object.keys(bindings).length === 0) return null
    return JSON.stringify(bindings, null, 2)
}

export function attemptSpanDetail(span: AttemptSpan, href: string): { span: Span; query: TimedQuery | null } {
    return {
        span: { ...span, href },
        query: span.kind === 'query' ? { uuid: span.id, sql: span.label } : null,
    }
}
