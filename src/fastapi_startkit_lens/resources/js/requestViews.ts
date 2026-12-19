export type RequestsView = 'requests' | 'routes'

export type RouteSortKey = 'path' | 'count' | 'client_error' | 'server_error' | 'avg_ms' | 'p95_ms' | 'max_ms'

export type SortDirection = 'asc' | 'desc'

export interface RouteSort {
    key: RouteSortKey
    direction: SortDirection
}

export interface SortableRoute {
    method: string
    path: string
    count: number
    client_error: number
    server_error: number
    avg_ms: number | null
    p95_ms: number | null
    max_ms: number | null
}

export const VIEW_OPTIONS: { value: RequestsView; label: string }[] = [
    { value: 'requests', label: 'Requests' },
    { value: 'routes', label: 'Routes' },
]

export const DEFAULT_ROUTE_SORT: RouteSort = { key: 'count', direction: 'desc' }

const SECOND_MS = 1000
const AGE_UNITS: [number, string][] = [
    [86_400, 'd'],
    [3_600, 'h'],
    [60, 'm'],
    [1, 's'],
]

export function nextRouteSort(current: RouteSort, key: RouteSortKey): RouteSort {
    if (current.key === key) return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
    return { key, direction: key === 'path' ? 'asc' : 'desc' }
}

function compareRoutes(a: SortableRoute, b: SortableRoute, key: RouteSortKey): number {
    if (key === 'path') return a.path.localeCompare(b.path) || a.method.localeCompare(b.method)
    return (a[key] ?? -Infinity) - (b[key] ?? -Infinity)
}

export function sortRoutes<T extends SortableRoute>(routes: T[], sort: RouteSort): T[] {
    const direction = sort.direction === 'asc' ? 1 : -1
    return [...routes].sort((a, b) => direction * compareRoutes(a, b, sort.key))
}

export function formatAgo(createdAtMs: number, nowMs: number): string {
    const seconds = Math.floor((nowMs - createdAtMs) / SECOND_MS)
    if (seconds < 1) return 'just now'
    const [size, unit] = AGE_UNITS.find(([unitSeconds]) => seconds >= unitSeconds) ?? AGE_UNITS[AGE_UNITS.length - 1]
    return `${Math.floor(seconds / size)}${unit} ago`
}

export function userLabel(userId: string | number | null | undefined): string {
    return userId == null || userId === '' ? 'guest' : `user:${userId}`
}
