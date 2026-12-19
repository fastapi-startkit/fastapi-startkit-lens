import { config } from '@lens/config'
import { writeHeaders } from '@lens/csrf'
import type { PruneDraft } from '@lens/pruneSettings'
import type { TimeDisplay } from '@lens/timeDisplay'
import type {
    CallFilter,
    Entry,
    ExceptionGroupDetail,
    ExceptionGroupPage,
    ExceptionGroupStatus,
    ExceptionOverview,
    ExceptionsSummary,
    JobClass,
    JobDetail,
    JobFilter,
    JobRunPage,
    JobsDashboard,
    LogLevel,
    LogPage,
    LogRelated,
    LogsDashboard,
    OutgoingDashboard,
    OutgoingDetail,
    QueriesDashboard,
    QueryShapeDetail,
    QueryShapePage,
    QueryShapeSort,
    RequestContext,
    RequestFilter,
    RequestPage,
    RequestQuery,
    RequestsDashboard,
    Retryable,
    RetryResult,
    RouteKey,
    RouteStats,
    RouteSummary,
    SlowQuery,
    LensSettings,
    Threshold,
    ThresholdMetric,
} from '@lens/types'

const writeRequestHeaders = () => writeHeaders(document.cookie)

function request(path: string, init?: RequestInit): Promise<Response> {
    return fetch(`${config.base}${path}`, {
        cache: 'no-store',
        ...init,
        headers: { Accept: 'application/json', ...init?.headers },
    })
}

async function getJson<T>(path: string, failure: string): Promise<T> {
    const response = await request(path)
    if (!response.ok) throw new Error(`${failure} (${response.status})`)
    return response.json()
}

async function getOptionalJson<T>(path: string, failure: string): Promise<T | null> {
    const response = await request(path)
    if (response.status === 404 || response.status === 405) return null
    if (!response.ok) throw new Error(`${failure} (${response.status})`)
    return response.json()
}

export async function fetchEntry(uuid: string): Promise<Entry | null> {
    const response = await request(`/entries/${encodeURIComponent(uuid)}`)
    if (response.status === 404) return null
    if (!response.ok) throw new Error(`Unable to load entry (${response.status})`)
    return response.json()
}

export async function fetchEntries(type: string | null, limit?: number): Promise<Entry[]> {
    const path = type ? `/${type}` : '/entries'
    const query = limit ? `?limit=${limit}` : ''
    const payload = await getJson<{ entries: Entry[] }>(`${path}${query}`, 'Unable to load entries')
    return payload.entries
}

export const ENTRY_LIST_LIMIT = 200

const rangeParam = (range: string) => `range=${range.toLowerCase()}`

export function fetchRequestsDashboard(range: string): Promise<RequestsDashboard> {
    return getJson(`/api/requests/dashboard?${rangeParam(range)}`, 'Unable to load requests')
}

export function fetchOutgoingDashboard(range: string, filter: CallFilter): Promise<OutgoingDashboard> {
    return getJson(`/api/outgoing/dashboard?${rangeParam(range)}&filter=${filter}`, 'Unable to load outgoing requests')
}

export function fetchOutgoingCall(uuid: string): Promise<OutgoingDetail | null> {
    return getOptionalJson(`/api/outgoing/${encodeURIComponent(uuid)}`, 'Unable to load outgoing request')
}

function routeParams(route: RouteKey, range: string, user: string | null): URLSearchParams {
    const params = new URLSearchParams({ range: range.toLowerCase(), method: route.method })
    if (route.route) params.set('route', route.route)
    if (user) params.set('user', user)
    return params
}

export function fetchRouteSummary(route: RouteKey, range: string, user: string | null): Promise<RouteSummary> {
    return getJson(`/api/requests/route?${routeParams(route, range, user)}`, 'Unable to load route')
}

export function fetchRequests(query: RequestQuery): Promise<RequestPage> {
    const params = routeParams(query.route, query.range, query.user)
    if (query.status) params.set('status', query.status)
    if (query.minDurationMs != null) params.set('min_duration_ms', String(query.minDurationMs))
    if (query.search.trim()) params.set('search', query.search.trim())
    if (query.beforeId) params.set('before_id', String(query.beforeId))
    return getJson(`/request?${params}`, 'Unable to load requests')
}

function listParams(range: string, filter: RequestFilter, search: string): URLSearchParams {
    const params = new URLSearchParams({ range: range.toLowerCase(), filter })
    if (search.trim()) params.set('search', search.trim())
    return params
}

export function fetchRequestList(
    range: string,
    filter: RequestFilter,
    search: string,
    beforeId?: number,
): Promise<RequestPage> {
    const params = listParams(range, filter, search)
    if (beforeId) params.set('before_id', String(beforeId))
    return getJson(`/request?${params}`, 'Unable to load requests')
}

export async function fetchRouteStats(range: string, filter: RequestFilter, search: string): Promise<RouteStats[]> {
    const payload = await getJson<{ routes: RouteStats[] }>(
        `/api/requests/routes?${listParams(range, filter, search)}`,
        'Unable to load routes',
    )
    return payload.routes
}

export function fetchLogsDashboard(range: string): Promise<LogsDashboard> {
    return getJson(`/api/logs/dashboard?${rangeParam(range)}`, 'Unable to load logs')
}

export function fetchLogs(
    range: string,
    levels: LogLevel[],
    logger: string,
    search: string,
    before?: { created_at: string; id: number },
): Promise<LogPage> {
    const params = new URLSearchParams({ range: range.toLowerCase() })
    levels.forEach((level) => params.append('level', level))
    if (logger) params.set('logger', logger)
    if (search.trim()) params.set('search', search.trim())
    if (before) {
        params.set('before_at', before.created_at)
        params.set('before_id', String(before.id))
    }
    return getJson(`/api/logs?${params}`, 'Unable to load logs')
}

export async function fetchLoggers(range: string): Promise<string[]> {
    const payload = await getJson<{ loggers: string[] }>(
        `/api/logs/loggers?${rangeParam(range)}`,
        'Unable to load loggers',
    )
    return payload.loggers
}

export function fetchLogRelated(uuid: string): Promise<LogRelated> {
    return getJson(`/api/logs/${encodeURIComponent(uuid)}/related`, 'Unable to load related entries')
}

export function fetchJobsDashboard(range: string): Promise<JobsDashboard | null> {
    return getOptionalJson(`/api/jobs/dashboard?${rangeParam(range)}`, 'Unable to load jobs')
}

export async function fetchJobClasses(range: string): Promise<JobClass[]> {
    const payload = await getJson<{ classes: JobClass[] }>(
        `/api/jobs/classes?${rangeParam(range)}`,
        'Unable to load job classes',
    )
    return payload.classes
}

export function fetchJobRuns(
    range: string,
    status: JobFilter,
    search: string,
    queue: string,
    beforeId?: number,
): Promise<JobRunPage> {
    const params = new URLSearchParams({ range: range.toLowerCase(), status })
    if (search.trim()) params.set('search', search.trim())
    if (queue) params.set('queue', queue)
    if (beforeId) params.set('before_id', String(beforeId))
    return getJson(`/job/runs?${params}`, 'Unable to load job runs')
}

export async function fetchSlowQueries(range: string): Promise<SlowQuery[] | null> {
    const payload = await getOptionalJson<{ queries: SlowQuery[] }>(
        `/api/queries/slow?${rangeParam(range)}`,
        'Unable to load slow queries',
    )
    return payload?.queries ?? null
}

export function fetchQueriesDashboard(range: string): Promise<QueriesDashboard> {
    return getJson(`/api/queries/dashboard?${rangeParam(range)}`, 'Unable to load queries')
}

export const QUERY_SHAPE_LIMIT = 100

export function fetchQueryShapes(range: string, sort: QueryShapeSort): Promise<QueryShapePage> {
    const params = new URLSearchParams({ range: range.toLowerCase(), sort, limit: String(QUERY_SHAPE_LIMIT) })
    return getJson(`/api/queries/shapes?${params}`, 'Unable to load query shapes')
}

export function fetchQueryShape(familyHash: string, range: string): Promise<QueryShapeDetail | null> {
    return getOptionalJson(
        `/api/queries/shapes/${encodeURIComponent(familyHash)}?${rangeParam(range)}`,
        'Unable to load query shape',
    )
}

export function fetchExceptionGroups(range: string): Promise<ExceptionGroupPage | null> {
    return getOptionalJson(`/api/exceptions/groups?${rangeParam(range)}`, 'Unable to load exceptions')
}

export interface ExceptionGroupQuery {
    range: string
    user: string
    search: string
    status: ExceptionGroupStatus
    limit: number
}

export function fetchExceptionGroupPage(query: ExceptionGroupQuery): Promise<ExceptionGroupPage> {
    const params = new URLSearchParams({ range: query.range.toLowerCase(), status: query.status, limit: String(query.limit) })
    if (query.user) params.set('user', query.user)
    if (query.search.trim()) params.set('search', query.search.trim())
    return getJson(`/api/exceptions/groups?${params}`, 'Unable to load exception groups')
}

export function fetchExceptionsSummary(range: string, user: string): Promise<ExceptionsSummary> {
    const userParam = user ? `&user=${encodeURIComponent(user)}` : ''
    return getJson(`/api/exceptions/summary?${rangeParam(range)}${userParam}`, 'Unable to load exceptions')
}

export function fetchExceptionOverview(uuid: string, range: string, user: string): Promise<ExceptionOverview> {
    const userParam = user ? `&user=${encodeURIComponent(user)}` : ''
    return getJson(`/api/exceptions/${encodeURIComponent(uuid)}/overview?${rangeParam(range)}${userParam}`, 'Unable to load exception')
}

export async function setExceptionIgnored(familyHash: string, ignored: boolean): Promise<void> {
    const response = await request(`/api/exceptions/${encodeURIComponent(familyHash)}/ignore`, {
        method: ignored ? 'POST' : 'DELETE',
        headers: writeRequestHeaders(),
    })
    if (!response.ok) throw new Error(`Unable to update exception (${response.status})`)
}

export async function fetchThresholds(range: string): Promise<Threshold[] | null> {
    const payload = await getOptionalJson<{ thresholds: Threshold[] }>(
        `/api/thresholds?${rangeParam(range)}`,
        'Unable to load thresholds',
    )
    return payload?.thresholds ?? null
}

export async function createThreshold(metric: ThresholdMetric, value: number): Promise<Threshold> {
    const response = await request('/api/thresholds', {
        method: 'POST',
        headers: writeRequestHeaders(),
        body: JSON.stringify({ metric, value }),
    })
    if (!response.ok) throw new Error(`Unable to add threshold (${response.status})`)
    return response.json()
}

export function fetchRetryable(range: string, search: string, queue: string): Promise<Retryable> {
    const params = new URLSearchParams({ range: range.toLowerCase() })
    if (search.trim()) params.set('search', search.trim())
    if (queue) params.set('queue', queue)
    return getJson(`/api/jobs/retryable?${params}`, 'Unable to count retryable jobs')
}

export async function retryFailedJobs(range: string, search: string, queue: string): Promise<RetryResult> {
    const response = await request('/api/jobs/retry', {
        method: 'POST',
        headers: writeRequestHeaders(),
        body: JSON.stringify({ range: range.toLowerCase(), search: search.trim(), queue }),
    })
    if (!response.ok) throw new Error(`Unable to retry failed jobs (${response.status})`)
    return response.json()
}

export function fetchJobDetail(uuid: string): Promise<JobDetail | null> {
    return getOptionalJson(`/api/jobs/${encodeURIComponent(uuid)}`, 'Unable to load job')
}

export async function retryJob(uuid: string): Promise<void> {
    const response = await request(`/api/jobs/${encodeURIComponent(uuid)}/retry`, { method: 'POST', headers: writeRequestHeaders() })
    if (response.ok) return
    const detail = await response.json().then((body) => body?.detail).catch(() => null)
    throw new Error(typeof detail === 'string' ? detail : `Unable to retry job (${response.status})`)
}

export function fetchRequestContext(uuid: string): Promise<RequestContext | null> {
    return getOptionalJson(`/api/requests/${encodeURIComponent(uuid)}/context`, 'Unable to load request timeline')
}

export function fetchExceptionGroup(
    uuid: string,
    range: string,
    user: string | null,
): Promise<ExceptionGroupDetail | null> {
    const userParam = user ? `&user=${encodeURIComponent(user)}` : ''
    return getOptionalJson(
        `/api/exceptions/${encodeURIComponent(uuid)}/group?${rangeParam(range)}${userParam}`,
        'Unable to load exception',
    )
}

export async function setExceptionResolved(familyHash: string, resolved: boolean): Promise<void> {
    const response = await request(`/api/exceptions/${encodeURIComponent(familyHash)}/resolve`, {
        method: resolved ? 'POST' : 'DELETE',
        headers: writeRequestHeaders(),
    })
    if (!response.ok) throw new Error(`Unable to update exception (${response.status})`)
}

export function fetchSettings(): Promise<LensSettings> {
    return getJson('/api/settings', 'Unable to load settings')
}

export async function saveSettings(
    draft: PruneDraft & TimeDisplay,
): Promise<Pick<LensSettings, 'schedule' | 'display'>> {
    const response = await request('/api/settings', {
        method: 'PUT',
        headers: writeRequestHeaders(),
        body: JSON.stringify(draft),
    })
    if (!response.ok) throw new Error(`Unable to save the settings (${response.status})`)
    return response.json()
}

export async function deleteAllEntries(confirmation: string): Promise<number> {
    const response = await request('/api/settings/clear', {
        method: 'POST',
        headers: writeRequestHeaders(),
        body: JSON.stringify({ confirmation }),
    })
    if (!response.ok) throw new Error(`Unable to delete entries (${response.status})`)
    const payload: { removed: number } = await response.json()
    return payload.removed
}

export function errorMessage(error: unknown): string {
    return error instanceof Error ? error.message : String(error)
}
