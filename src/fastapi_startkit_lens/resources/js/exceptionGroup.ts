import { ENTRY_LIST_LIMIT, fetchEntries, fetchEntry, fetchExceptionGroup, fetchExceptionGroups } from '@lens/api'
import { groupExceptionEntries, summaryParts } from '@lens/exceptions'
import { parseTimestamp } from '@lens/format'
import type { Entry, ExceptionContent, ExceptionGroupDetail, ExceptionGroupPage, ExceptionOccurrence } from '@lens/types'
import { type Range, RANGE_MS } from '@lens/ui'

const DETAIL_LIMIT = 50
const BUCKET_COUNT = 24
const DAY_MS = 86_400_000
const WEEK_MS = 7 * DAY_MS

interface Sighting {
    entry: Entry
    content: ExceptionContent | null
    time: number
}

export async function loadExceptionGroups(range: Range): Promise<ExceptionGroupPage> {
    const grouped = await fetchExceptionGroups(range)
    if (grouped) return grouped
    const groups = groupExceptionEntries(await fetchEntries('exception', ENTRY_LIST_LIMIT), Date.now() - RANGE_MS[range])
    return { groups, total: groups.length, unresolved: groups.length, ignored: 0 }
}

export function requestLabel(content: ExceptionContent): string | null {
    return content.path ? `${content.method ?? ''} ${content.path}`.trim() : null
}

const sourceOf = (content: ExceptionContent | null) => (content ? (requestLabel(content) ?? content.entrypoint ?? '—') : '—')
const userIdOf = (content: ExceptionContent | null) => (content?.user_id == null ? null : String(content.user_id))

function buckets(sightings: Sighting[], range: Range, now: number): ExceptionGroupDetail['buckets'] {
    const width = RANGE_MS[range] / BUCKET_COUNT
    const start = now - RANGE_MS[range]
    return Array.from({ length: BUCKET_COUNT }, (_, index) => {
        const from = start + index * width
        const inBucket = sightings.filter((sighting) => sighting.time >= from && sighting.time < from + width)
        const handled = inBucket.filter((sighting) => sighting.content?.handled).length
        return { start: new Date(from).toISOString(), handled, unhandled: inBucket.length - handled }
    })
}

function occurrence(sighting: Sighting): ExceptionOccurrence {
    const userId = userIdOf(sighting.content)
    return {
        uuid: sighting.entry.uuid,
        created_at: sighting.entry.created_at,
        source: sourceOf(sighting.content),
        message: sighting.content?.message ?? summaryParts(sighting.entry.summary).message,
        user: userId == null ? null : { id: userId },
        request_uuid: null,
    }
}

async function sightingsOf(entry: Entry): Promise<Sighting[]> {
    const siblings = (await fetchEntries('exception', ENTRY_LIST_LIMIT)).filter((other) => other.summary === entry.summary)
    const details = await Promise.all(siblings.slice(0, DETAIL_LIMIT).map((other) => (other.uuid === entry.uuid ? entry : fetchEntry(other.uuid))))
    return siblings.map((other, index) => ({
        entry: other,
        content: (details[index]?.content as ExceptionContent | undefined) ?? null,
        time: parseTimestamp(other.created_at),
    }))
}

function distinct(values: (string | null | undefined)[]): string[] {
    return [...new Set(values.filter((value): value is string => Boolean(value)))]
}

async function derivedGroup(entry: Entry, range: Range, user: string | null): Promise<ExceptionGroupDetail> {
    const content = entry.content as ExceptionContent
    const now = Date.now()
    const all = await sightingsOf(entry)
    const matching = user ? all.filter((sighting) => userIdOf(sighting.content) === user) : all
    const oldest = matching.at(-1)
    const contents = matching.map((sighting) => sighting.content)

    return {
        family_hash: null,
        first_seen: oldest?.entry.created_at ?? entry.created_at,
        last_seen: matching[0]?.entry.created_at ?? entry.created_at,
        first_reported_in: oldest ? sourceOf(oldest.content) : null,
        python_versions: distinct(contents.map((item) => item?.python_version)),
        startkit_versions: distinct(contents.map((item) => item?.startkit_version)),
        servers: distinct(contents.map((item) => item?.hostname)),
        impacted_users: distinct(all.map((sighting) => userIdOf(sighting.content))).length,
        occurrences_7d: matching.filter((sighting) => sighting.time >= now - WEEK_MS).length,
        occurrences_24h: matching.filter((sighting) => sighting.time >= now - DAY_MS).length,
        buckets: buckets(matching, range, now),
        occurrences: matching.filter((sighting) => sighting.time >= now - RANGE_MS[range]).map(occurrence),
        user: content.user_id == null ? null : { id: content.user_id },
        resolved_at: null,
    }
}

export async function loadExceptionGroup(entry: Entry, range: Range, user: string | null): Promise<ExceptionGroupDetail> {
    return (await fetchExceptionGroup(entry.uuid, range, user)) ?? derivedGroup(entry, range, user)
}
