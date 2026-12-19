import { outgoingCallPath } from '@lens/router'
import type { RequestContent, Span, SpanKind, TimedException, TimedOutgoing, TimedQuery } from '@lens/types'

export type SpanFilter = 'lifecycle' | 'queries' | 'cache' | 'outgoing'

export interface SpanRow {
    span: Span
    depth: number
    hasChildren: boolean
    slow: boolean
    query: TimedQuery | null
}

const ROOT_ID = 'request'
const TICK_STEPS = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 30000, 60000]
const TARGET_TICKS = 5

export function filterOf(kind: SpanKind): SpanFilter {
    if (kind === 'query') return 'queries'
    if (kind === 'outgoing') return 'outgoing'
    return kind === 'cache' ? 'cache' : 'lifecycle'
}

function querySpan(query: TimedQuery, parent: string): Span {
    return {
        id: `query-${query.uuid}`,
        kind: 'query',
        label: (query.sql ?? '').replace(/\s+/g, ' ').trim(),
        parent,
        start_ms: query.offset_ms ?? null,
        duration_ms: query.duration_ms ?? 0,
    }
}

function exceptionSpan(exception: TimedException, parent: string): Span {
    return {
        id: `exception-${exception.uuid}`,
        kind: 'exception',
        label: [exception.class, exception.message].filter(Boolean).join(': '),
        parent,
        start_ms: exception.offset_ms,
        duration_ms: 0,
    }
}

function outgoingSpan(call: TimedOutgoing, parent: string): Span {
    return {
        id: `outgoing-${call.uuid}`,
        kind: 'outgoing',
        label: [call.method, call.url].filter(Boolean).join(' '),
        parent,
        start_ms: call.offset_ms,
        duration_ms: call.duration_ms ?? 0,
        href: outgoingCallPath(call.uuid),
    }
}

function enclosingSpan(spans: Span[], offset: number | null | undefined, rootId: string): string {
    if (offset == null) return rootId
    const containers = spans.filter((span) => span.start_ms != null && span.start_ms <= offset && offset <= span.start_ms + span.duration_ms)
    const innermost = containers.sort((a, b) => a.duration_ms - b.duration_ms)[0]
    return innermost?.id ?? rootId
}

export function buildSpans(
    content: RequestContent,
    queries: TimedQuery[],
    exceptions: TimedException[] = [],
    outgoing: TimedOutgoing[] = [],
): { spans: Span[]; timed: boolean } {
    const recorded = content.spans ?? []
    const root: Span = recorded.find((span) => span.parent === null) ?? {
        id: ROOT_ID,
        kind: 'request',
        label: `${content.method ?? ''} ${content.route ?? content.path ?? ''}`.trim(),
        parent: null,
        start_ms: 0,
        duration_ms: content.duration_ms ?? 0,
    }
    const lifecycle = [root, ...recorded.filter((span) => span !== root && span.kind !== 'query')]
    const querySpans = queries.map((query) => querySpan(query, enclosingSpan(lifecycle, query.offset_ms, root.id)))
    const exceptionSpans = exceptions.map((exception) => exceptionSpan(exception, enclosingSpan(lifecycle, exception.offset_ms, root.id)))
    const outgoingSpans = outgoing.map((call) => outgoingSpan(call, enclosingSpan(lifecycle, call.offset_ms, root.id)))

    return { spans: [...lifecycle, ...querySpans, ...outgoingSpans, ...exceptionSpans], timed: recorded.length > 0 && queries.every((query) => query.offset_ms != null) }
}

function byStart(a: Span, b: Span): number {
    return (a.start_ms ?? Number.MAX_SAFE_INTEGER) - (b.start_ms ?? Number.MAX_SAFE_INTEGER)
}

export function flattenSpans(
    spans: Span[],
    queries: TimedQuery[],
    options: { collapsed: Set<string>; visible: Set<SpanFilter>; slowMs: number },
): SpanRow[] {
    const children = new Map<string | null, Span[]>()
    for (const span of spans) children.set(span.parent, [...(children.get(span.parent) ?? []), span])
    const queryFor = new Map(queries.map((query) => [`query-${query.uuid}`, query]))
    const rows: SpanRow[] = []

    const visit = (span: Span, depth: number) => {
        const kids = [...(children.get(span.id) ?? [])].sort(byStart)
        const query = queryFor.get(span.id) ?? null
        const shown = span.parent === null || options.visible.has(filterOf(span.kind))
        if (shown) {
            rows.push({ span, depth, hasChildren: kids.length > 0, slow: query ? Boolean(query.slow) : false, query })
        }
        if (options.collapsed.has(span.id)) return
        kids.forEach((kid) => visit(kid, shown ? depth + 1 : depth))
    }

    ;(children.get(null) ?? []).forEach((root) => visit(root, 0))
    return rows
}

const KIND_NAMES: Partial<Record<SpanKind, string>> = { handler: 'controller', serialize: 'render', sending: 'sending', outgoing: 'http out' }

export function kindName(kind: SpanKind): string {
    return (KIND_NAMES[kind] ?? kind).replace('_', ' ')
}

export function axisTicks(totalMs: number): number[] {
    const step = TICK_STEPS.find((candidate) => totalMs / candidate <= TARGET_TICKS) ?? TICK_STEPS.at(-1)!
    const ticks: number[] = []
    for (let tick = 0; tick <= totalMs; tick += step) ticks.push(tick)
    return ticks
}

export function timeBreakdown(spans: Span[], totalMs: number): { database: number; cache: number; outgoing: number; app: number } {
    const sum = (kind: SpanKind) => spans.filter((span) => span.kind === kind).reduce((total, span) => total + span.duration_ms, 0)
    const database = sum('query')
    const cache = sum('cache')
    const outgoing = sum('outgoing')
    return { database, cache, outgoing, app: Math.max(totalMs - database - cache - outgoing, 0) }
}
