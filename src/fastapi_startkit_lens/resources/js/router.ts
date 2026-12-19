import { config } from '@lens/config'
import type { RouteKey } from '@lens/types'
import { shallowRef } from 'vue'

export type Route =
    | { name: 'dashboard' }
    | { name: 'query'; uuid: string }
    | { name: 'queries'; shape: string | null }
    | { name: 'request'; uuid: string }
    | { name: 'exception'; uuid: string }
    | { name: 'requests' }
    | { name: 'route'; key: RouteKey }
    | { name: 'jobs' }
    | { name: 'exceptions' }
    | { name: 'logs' }
    | { name: 'job'; uuid: string }
    | { name: 'outgoing' }
    | { name: 'outgoing-call'; uuid: string }
    | { name: 'list'; type: string | null; entry: string | null }

export const requestsPath = `${config.base}/requests`

export const UNMATCHED_METHOD = 'ANY'

const routesPath = `${requestsPath}/routes`

export function routePath(key: RouteKey): string {
    const params = new URLSearchParams({ method: key.method })
    if (key.route) params.set('route', key.route)
    return `${routesPath}?${params}`
}
export const logsPath = `${config.base}/logs`

export const jobsPath = `${config.base}/jobs`

export const exceptionsPath = `${config.base}/exceptions`

export function jobPath(uuid: string): string {
    return `${jobsPath}/${encodeURIComponent(uuid)}`
}

export const outgoingPath = `${config.base}/outgoing`

export function outgoingCallPath(uuid: string): string {
    return `${outgoingPath}/${encodeURIComponent(uuid)}`
}

export const queriesPath = `${config.base}/queries`

export function queryShapePath(familyHash: string | null): string {
    return familyHash ? `${queriesPath}?${new URLSearchParams({ shape: familyHash })}` : queriesPath
}

export function queryPath(uuid: string): string {
    return `${config.base}/queries/${encodeURIComponent(uuid)}`
}

export function requestPath(uuid: string): string {
    return `${config.base}/requests/${encodeURIComponent(uuid)}`
}

export function exceptionPath(uuid: string): string {
    return `${config.base}/exceptions/${encodeURIComponent(uuid)}`
}

export function listPath(type: string | null): string {
    return type ? `${config.base}?type=${encodeURIComponent(type)}` : config.base
}

const DETAIL_PATHS: Record<string, (uuid: string) => string> = {
    query: queryPath,
    request: requestPath,
    exception: exceptionPath,
    job: jobPath,
    outgoing: outgoingCallPath,
}

export function hasDetailPage(type: string): boolean {
    return type in DETAIL_PATHS
}

export function entryPath(item: { type: string; uuid: string }): string {
    return DETAIL_PATHS[item.type]?.(item.uuid) ?? `${config.base}?entry=${item.uuid}`
}

function detailRoute(segment: string): string | null {
    const match = location.pathname.match(new RegExp(`^${config.base}/${segment}/([^/]+)/?$`))
    return match ? decodeURIComponent(match[1]) : null
}

function routeKey(): RouteKey | null {
    if (!new RegExp(`^${routesPath}/?$`).test(location.pathname)) return null
    const params = new URLSearchParams(location.search)
    const method = (params.get('method') ?? UNMATCHED_METHOD).toUpperCase()
    const route = params.get('route')
    return method === UNMATCHED_METHOD || !route ? { method: UNMATCHED_METHOD, route: null } : { method, route }
}

function currentRoute(): Route {
    const key = routeKey()
    if (key) return { name: 'route', key }
    const query = detailRoute('queries')
    if (query) return { name: 'query', uuid: query }
    const request = detailRoute('requests')
    if (request) return { name: 'request', uuid: request }
    const exception = detailRoute('exceptions')
    if (exception) return { name: 'exception', uuid: exception }
    const job = detailRoute('jobs')
    if (job) return { name: 'job', uuid: job }
    const call = detailRoute('outgoing')
    if (call) return { name: 'outgoing-call', uuid: call }
    if (new RegExp(`^${requestsPath}/?$`).test(location.pathname)) return { name: 'requests' }
    if (new RegExp(`^${jobsPath}/?$`).test(location.pathname)) return { name: 'jobs' }
    if (new RegExp(`^${queriesPath}/?$`).test(location.pathname))
        return { name: 'queries', shape: new URLSearchParams(location.search).get('shape') }
    if (new RegExp(`^${exceptionsPath}/?$`).test(location.pathname)) return { name: 'exceptions' }
    if (new RegExp(`^${logsPath}/?$`).test(location.pathname)) return { name: 'logs' }
    if (new RegExp(`^${outgoingPath}/?$`).test(location.pathname)) return { name: 'outgoing' }

    const params = new URLSearchParams(location.search)
    const type = params.get('type')
    const entry = params.get('entry')
    if (!type && !entry) return { name: 'dashboard' }
    return { name: 'list', type: type && config.types.includes(type) ? type : null, entry }
}

export const route = shallowRef<Route>(currentRoute())

export function navigate(path: string, { scroll = true } = {}): void {
    history.pushState(null, '', path)
    if (scroll) window.scrollTo(0, 0)
    route.value = currentRoute()
}

export function listenToHistory(): void {
    window.addEventListener('popstate', () => {
        route.value = currentRoute()
    })
}

export function isPlainClick(event: MouseEvent): boolean {
    return !(event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0)
}
