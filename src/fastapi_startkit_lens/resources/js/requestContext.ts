import { ENTRY_LIST_LIMIT, fetchEntries, fetchEntry, fetchRequestContext } from '@lens/api'
import { formatPrecise, parseTimestamp } from '@lens/format'
import type { ComparedRequest, Entry, QueryContent, RequestContent, RequestContext, TimedQuery } from '@lens/types'

const QUERY_FETCH_LIMIT = 50
const COLD_RATIO = 2

async function batchQueries(entry: Entry): Promise<TimedQuery[]> {
    const related = (entry.batch ?? []).filter((item) => item.type === 'query').slice(0, QUERY_FETCH_LIMIT)
    const loaded = await Promise.all(related.map((item) => fetchEntry(item.uuid)))
    return loaded.filter((item): item is Entry => item !== null).map((item) => ({ uuid: item.uuid, ...(item.content as QueryContent) }))
}

export const databaseMs = (queries: TimedQuery[]) => queries.reduce((total, query) => total + (query.duration_ms ?? 0), 0)

const userTag = (entry: Entry) => entry.tags.find((tag) => tag.startsWith('user:')) ?? null

const routeKey = (entry: Entry) => entry.summary.split(' -> ')[0]

function explanation(current: TimedQuery[], compared: TimedQuery[], seconds: number): string {
    const currentMs = databaseMs(current)
    const comparedMs = databaseMs(compared)
    const when = `${Math.abs(seconds)} seconds ${seconds >= 0 ? 'later' : 'earlier'}`
    if (current.length !== compared.length) return `That request ran ${compared.length} ${compared.length === 1 ? 'query' : 'queries'} instead of ${current.length}, so the difference comes from the code path, not the database.`
    if (currentMs > comparedMs * COLD_RATIO) {
        return `The same ${compared.length === 1 ? 'query' : `${compared.length} queries`} took ${formatPrecise(comparedMs)} ${when}, so the slow run is most likely a cold connection or cache, not the query plan.`
    }
    return `The same queries took ${formatPrecise(comparedMs)} ${when}, in line with this request.`
}

async function compare(entry: Entry, neighbours: Entry[], queries: TimedQuery[]): Promise<ComparedRequest | null> {
    const user = userTag(entry)
    if (!user) return null
    const at = parseTimestamp(entry.created_at)
    const candidates = neighbours.filter((other) => other.uuid !== entry.uuid && routeKey(other) === routeKey(entry) && userTag(other) === user)
    const nearest = candidates.sort((a, b) => Math.abs(parseTimestamp(a.created_at) - at) - Math.abs(parseTimestamp(b.created_at) - at))[0]
    if (!nearest) return null

    const full = await fetchEntry(nearest.uuid)
    if (!full) return null
    const content = full.content as RequestContent
    const compared = await batchQueries(full)
    const seconds = Math.round((parseTimestamp(full.created_at) - at) / 1000)

    return {
        uuid: full.uuid,
        status_code: content.status_code ?? 0,
        duration_ms: content.duration_ms ?? 0,
        database_ms: databaseMs(compared),
        created_at: full.created_at,
        seconds_apart: seconds,
        queries: [],
        explanation: explanation(queries, compared, seconds),
    }
}

async function derivedContext(entry: Entry): Promise<RequestContext> {
    const [queries, neighbours] = await Promise.all([batchQueries(entry), fetchEntries('request', ENTRY_LIST_LIMIT).catch(() => [])])
    const index = neighbours.findIndex((other) => other.uuid === entry.uuid)
    const comparison = await compare(entry, neighbours, queries).catch(() => null)

    return {
        previous: index >= 0 ? (neighbours[index + 1]?.uuid ?? null) : null,
        next: index > 0 ? neighbours[index - 1].uuid : null,
        queries,
        exceptions: [],
        outgoing: [],
        comparison,
    }
}

export async function loadRequestContext(entry: Entry): Promise<RequestContext> {
    return (await fetchRequestContext(entry.uuid)) ?? derivedContext(entry)
}
