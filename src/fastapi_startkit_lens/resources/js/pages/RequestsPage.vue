<script setup lang="ts">
import { errorMessage, fetchRequestList, fetchRequestsDashboard, fetchRouteStats } from '@lens/api'
import DurationChart from '@lens/components/DurationChart.vue'
import EntryDetailModal from '@lens/components/EntryDetailModal.vue'
import RequestsChart from '@lens/components/RequestsChart.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import { formatCount, formatMs, formatTimestamp, latencyClass, parseTimestamp } from '@lens/format'
import {
    DEFAULT_ROUTE_SORT,
    formatAgo,
    nextRouteSort,
    type RequestsView,
    type RouteSort,
    type RouteSortKey,
    sortRoutes,
    userLabel,
    VIEW_OPTIONS,
} from '@lens/requestViews'
import { isPlainClick, navigate, requestPath, routePath } from '@lens/router'
import type { RequestFilter, RequestRow, RequestsDashboard, RouteStats } from '@lens/types'
import {
    BUTTON,
    ERROR_BANNER,
    METHOD_CLASSES,
    type Range,
    RANGES,
    STATUS_BADGE_CLASSES,
    statusClass,
} from '@lens/ui'
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'

const TABS: { value: RequestFilter; label: string }[] = [
    { value: 'all', label: 'View all' },
    { value: 'errors', label: 'Errors' },
    { value: 'slow', label: 'Slow' },
]
const ROUTE_COLUMNS: { key: RouteSortKey; label: string; numeric: boolean }[] = [
    { key: 'path', label: 'PATH', numeric: false },
    { key: 'count', label: 'COUNT', numeric: true },
    { key: 'client_error', label: '4XX', numeric: true },
    { key: 'server_error', label: '5XX', numeric: true },
    { key: 'avg_ms', label: 'AVG', numeric: true },
    { key: 'p95_ms', label: 'P95', numeric: true },
    { key: 'max_ms', label: 'MAX', numeric: true },
]
const ARIA_SORT = { asc: 'ascending', desc: 'descending' } as const
const ROUTES_GRID =
    'grid min-w-[860px] grid-cols-[96px_minmax(220px,1fr)_96px_88px_88px_96px_96px_96px] items-center px-5'
const REQUESTS_GRID =
    'grid min-w-[840px] grid-cols-[176px_80px_minmax(220px,1fr)_88px_120px_104px] items-center px-5'
const ROW_ACCENT = { ok: 'border-l-transparent', client_error: 'border-l-warn', server_error: 'border-l-danger' }
const NUM = 'text-right'
const SEARCH_DEBOUNCE_MS = 250
const FIND_SHORTCUT = /Mac|iPhone|iPad/.test(navigator.userAgent) ? '⌘F' : 'Ctrl F'

const range = ref<Range>('24H')
const filter = ref<RequestFilter>('all')
const view = ref<RequestsView>('requests')
const search = ref('')
const appliedSearch = ref('')
const searchInput = useTemplateRef<HTMLInputElement>('searchInput')
const data = ref<RequestsDashboard | null>(null)
const requests = ref<RequestRow[]>([])
const routeStats = ref<RouteStats[]>([])
const routeSort = ref<RouteSort>(DEFAULT_ROUTE_SORT)
const total = ref<number | null>(null)
const hasMore = ref(false)
const cursor = ref<number | undefined>()
const previousCursors = ref<(number | undefined)[]>([])
const loadedAt = ref(Date.now())
const inspecting = ref<string | null>(null)
const chartsLoading = ref(false)
const listLoading = ref(false)
const error = ref('')
let latestCharts = 0
let latestList = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined

async function loadCharts() {
    const ticket = ++latestCharts
    chartsLoading.value = true
    try {
        const payload = await fetchRequestsDashboard(range.value)
        if (ticket === latestCharts) data.value = payload
    } catch (e) {
        if (ticket === latestCharts) error.value = errorMessage(e)
    } finally {
        if (ticket === latestCharts) chartsLoading.value = false
    }
}

async function loadRoutes(ticket: number) {
    const stats = await fetchRouteStats(range.value, filter.value, appliedSearch.value)
    if (ticket === latestList) routeStats.value = stats
}

async function loadRequests(ticket: number) {
    const page = await fetchRequestList(range.value, filter.value, appliedSearch.value, cursor.value)
    if (ticket !== latestList) return
    requests.value = page.entries
    hasMore.value = page.has_more
    if (page.total != null) total.value = page.total
}

async function loadList() {
    const ticket = ++latestList
    listLoading.value = true
    try {
        await (view.value === 'routes' ? loadRoutes(ticket) : loadRequests(ticket))
        if (ticket === latestList) loadedAt.value = Date.now()
    } catch (e) {
        if (ticket === latestList) error.value = errorMessage(e)
    } finally {
        if (ticket === latestList) listLoading.value = false
    }
}

function firstPage() {
    error.value = ''
    cursor.value = undefined
    previousCursors.value = []
    return loadList()
}

function nextPage() {
    const last = requests.value.at(-1)
    if (!hasMore.value || !last) return
    previousCursors.value = [...previousCursors.value, cursor.value]
    cursor.value = last.id
    loadList()
}

function previousPage() {
    if (!previousCursors.value.length) return
    cursor.value = previousCursors.value.at(-1)
    previousCursors.value = previousCursors.value.slice(0, -1)
    loadList()
}

const sortedRoutes = computed(() => sortRoutes(routeStats.value, routeSort.value))
const heading = computed(() => {
    if (view.value === 'routes') {
        const count = routeStats.value.length
        return `${formatCount(count)} ${count === 1 ? 'route' : 'routes'}`
    }
    const count = total.value ?? requests.value.length
    return `${formatCount(count)} recent ${count === 1 ? 'request' : 'requests'}`
})
const emptyMessage = computed(() =>
    filter.value === 'all' && !appliedSearch.value
        ? 'No requests recorded in this range.'
        : 'No requests match this filter.',
)

function sortBy(key: RouteSortKey) {
    routeSort.value = nextRouteSort(routeSort.value, key)
}

function ariaSort(key: RouteSortKey) {
    return routeSort.value.key === key ? ARIA_SORT[routeSort.value.direction] : 'none'
}

function sortArrow(key: RouteSortKey) {
    return routeSort.value.key === key && routeSort.value.direction === 'asc' ? '▴' : '▾'
}

function routeLink(row: RouteStats): string {
    return routePath({ method: row.method, route: row.route })
}

function ago(row: RequestRow): string {
    return row.created_at ? formatAgo(parseTimestamp(row.created_at), loadedAt.value) : ''
}

function follow(event: MouseEvent, path: string) {
    if (!isPlainClick(event)) return
    event.preventDefault()
    navigate(path)
}

function inspect(event: MouseEvent, uuid: string) {
    if (!isPlainClick(event)) return
    event.preventDefault()
    inspecting.value = uuid
}

function focusSearchOnFind(event: KeyboardEvent) {
    if (!(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey || event.key.toLowerCase() !== 'f') return
    event.preventDefault()
    searchInput.value?.focus()
    searchInput.value?.select()
}

onMounted(() => window.addEventListener('keydown', focusSearchOnFind))
onBeforeUnmount(() => {
    window.removeEventListener('keydown', focusSearchOnFind)
    clearTimeout(searchTimer)
})

watch(search, (value) => {
    clearTimeout(searchTimer)
    searchTimer = setTimeout(() => (appliedSearch.value = value.trim()), SEARCH_DEBOUNCE_MS)
})
watch(range, loadCharts, { immediate: true })
watch([range, filter, view, appliedSearch], firstPage, { immediate: true })
</script>

<template>
    <section class="flex flex-col gap-6" :aria-busy="chartsLoading || listLoading">
        <div class="flex flex-wrap items-center justify-between gap-4">
            <h1 class="text-[28px] font-semibold tracking-[-0.02em]">Requests</h1>
            <div class="flex flex-wrap items-center gap-3">
                <span
                    class="inline-flex h-9 items-center gap-2 rounded-[10px] border border-line bg-surface px-3.5 text-xs font-medium text-fg-2"
                >
                    <svg
                        class="text-muted"
                        width="14"
                        height="14"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="2"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        aria-hidden="true"
                    >
                        <circle cx="12" cy="12" r="9" />
                        <path d="M12 8v5M12 16h.01" />
                    </svg>
                    All requests recorded
                </span>
                <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
            </div>
        </div>

        <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <div
            class="grid grid-cols-2 gap-5 transition-opacity max-[1100px]:grid-cols-1"
            :class="{ 'opacity-60': chartsLoading }"
        >
            <RequestsChart :data="data" :range="range" />
            <DurationChart :data="data" :range="range" show-max />
        </div>

        <section class="flex flex-col gap-3" :aria-label="view === 'routes' ? 'Routes' : 'Recent requests'">
            <div class="flex flex-wrap items-center justify-between gap-3">
                <div class="flex items-center gap-2.5 text-lg font-semibold">
                    <svg
                        class="text-muted"
                        width="17"
                        height="17"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.8"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        aria-hidden="true"
                    >
                        <circle cx="12" cy="12" r="9" />
                        <path
                            d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9s1.3-6.3 3.8-9z"
                        />
                    </svg>
                    {{ heading }}
                </div>
                <div class="flex flex-wrap items-center gap-3 max-md:w-full">
                    <label
                        class="flex h-9 w-[240px] max-w-full items-center gap-2 rounded-[10px] border border-input-line bg-surface px-3 text-muted focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent max-md:w-full"
                    >
                        <svg
                            width="14"
                            height="14"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            stroke-width="2"
                            stroke-linecap="round"
                            stroke-linejoin="round"
                            aria-hidden="true"
                        >
                            <circle cx="11" cy="11" r="7" />
                            <path d="M20 20l-4-4" />
                        </svg>
                        <span class="sr-only">Search requests</span>
                        <input
                            ref="searchInput"
                            v-model="search"
                            type="search"
                            placeholder="Search path, status, user"
                            class="min-w-0 grow bg-transparent text-[13px] text-fg outline-none placeholder:text-placeholder"
                        />
                        <kbd class="font-mono text-[10px] text-faint">{{ FIND_SHORTCUT }}</kbd>
                    </label>
                    <SegmentedControl v-model="filter" :options="TABS" label="Request filter" variant="tabs" />
                    <SegmentedControl v-model="view" :options="VIEW_OPTIONS" label="Group by" variant="tabs" />
                </div>
            </div>

            <div
                v-if="view === 'requests'"
                class="overflow-x-auto rounded-[14px] border border-line bg-surface font-mono shadow-[0_1px_2px_var(--color-shadow)] transition-opacity"
                :class="{ 'opacity-60': listLoading }"
                role="table"
            >
                <div
                    :class="REQUESTS_GRID"
                    class="h-11 border-b border-l-2 border-l-transparent border-b-line text-[11px] tracking-[0.06em] text-muted"
                    role="row"
                >
                    <span role="columnheader" aria-sort="descending">TIME ▾</span>
                    <span role="columnheader">METHOD</span>
                    <span role="columnheader">PATH</span>
                    <span role="columnheader">STATUS</span>
                    <span role="columnheader">USER</span>
                    <span role="columnheader" :class="NUM">DURATION</span>
                </div>
                <a
                    v-for="row in requests"
                    :key="row.uuid"
                    :href="requestPath(row.uuid)"
                    :class="[REQUESTS_GRID, ROW_ACCENT[statusClass(row.status_code)]]"
                    class="h-[52px] border-b border-l-2 border-b-row-line text-[13px] text-fg last:border-b-0 hover:bg-surface-muted hover:text-fg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                    role="row"
                    @click="inspect($event, row.uuid)"
                >
                    <span role="cell" class="flex flex-col leading-tight">
                        <span class="font-sans text-xs">{{ formatTimestamp(row.created_at) }}</span>
                        <span class="text-[11px] text-muted">{{ ago(row) }}</span>
                    </span>
                    <span role="cell" :class="METHOD_CLASSES[row.method ?? ''] ?? 'text-fg-2'">{{
                        row.method ?? '—'
                    }}</span>
                    <span role="cell" class="truncate" :title="row.path ?? undefined">{{
                        row.route ?? row.path ?? '—'
                    }}</span>
                    <span role="cell">
                        <span
                            class="rounded-full px-2 py-0.5 text-[11px] font-semibold"
                            :class="STATUS_BADGE_CLASSES[statusClass(row.status_code)]"
                            >{{ row.status_code ?? '—' }}</span
                        >
                    </span>
                    <span role="cell" class="truncate text-fg-2">{{ userLabel(row.user_id) }}</span>
                    <span role="cell" :class="[NUM, latencyClass(row.duration_ms)]">{{
                        formatMs(row.duration_ms)
                    }}</span>
                </a>
                <div v-if="!requests.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">
                    {{ emptyMessage }}
                </div>
            </div>

            <div
                v-else
                class="overflow-x-auto rounded-[14px] border border-line bg-surface font-mono shadow-[0_1px_2px_var(--color-shadow)] transition-opacity"
                :class="{ 'opacity-60': listLoading }"
                role="table"
            >
                <div
                    :class="ROUTES_GRID"
                    class="h-11 border-b border-line text-[11px] tracking-[0.06em] text-muted"
                    role="row"
                >
                    <span role="columnheader">METHOD</span>
                    <span
                        v-for="column in ROUTE_COLUMNS"
                        :key="column.key"
                        role="columnheader"
                        :class="{ [NUM]: column.numeric }"
                        :aria-sort="ariaSort(column.key)"
                    >
                        <button
                            type="button"
                            class="inline-flex cursor-pointer items-center gap-1.5 tracking-[0.06em] hover:text-fg focus-visible:outline-2 focus-visible:outline-accent"
                            :class="{ 'text-fg': routeSort.key === column.key }"
                            @click="sortBy(column.key)"
                        >
                            {{ column.label }}
                            <span :class="routeSort.key === column.key ? 'text-fg' : 'text-faint'" aria-hidden="true">{{
                                sortArrow(column.key)
                            }}</span>
                        </button>
                    </span>
                </div>
                <a
                    v-for="row in sortedRoutes"
                    :key="`${row.method} ${row.path}`"
                    :href="routeLink(row)"
                    :class="ROUTES_GRID"
                    class="h-12 border-b border-row-line text-[13px] text-fg last:border-b-0 hover:bg-surface-muted hover:text-fg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                    role="row"
                    @click="follow($event, routeLink(row))"
                >
                    <span role="cell" :class="METHOD_CLASSES[row.method] ?? 'text-fg-2'">{{ row.method }}</span>
                    <span role="cell" class="truncate" :title="row.path">{{ row.path }}</span>
                    <span role="cell" :class="NUM">{{ formatCount(row.count) }}</span>
                    <span v-if="row.client_error > 0" role="cell" :class="NUM" class="text-warn-fg"
                        ><span class="text-[10px] text-warn">▲</span> {{ formatCount(row.client_error) }}</span
                    >
                    <span v-else role="cell" :class="NUM" class="text-faint">0</span>
                    <span v-if="row.server_error > 0" role="cell" :class="NUM">
                        <span
                            class="inline-flex items-center gap-[5px] rounded-full bg-danger-soft px-2 py-0.5 text-danger-fg"
                        >
                            <span class="size-1.5 rounded-full bg-danger" />
                            {{ formatCount(row.server_error) }}
                        </span>
                    </span>
                    <span v-else role="cell" :class="NUM" class="text-faint">0</span>
                    <span role="cell" :class="NUM">{{ formatMs(row.avg_ms) }}</span>
                    <span role="cell" :class="[NUM, latencyClass(row.p95_ms)]">{{ formatMs(row.p95_ms) }}</span>
                    <span role="cell" :class="[NUM, latencyClass(row.max_ms)]">{{ formatMs(row.max_ms) }}</span>
                </a>
                <div v-if="!sortedRoutes.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">
                    {{ emptyMessage }}
                </div>
            </div>

            <nav
                v-if="view === 'requests' && (hasMore || previousCursors.length)"
                class="flex justify-center gap-2"
                aria-label="Pagination"
            >
                <button
                    type="button"
                    :class="BUTTON"
                    :disabled="!previousCursors.length || listLoading"
                    aria-label="Previous page"
                    @click="previousPage"
                >
                    <svg
                        width="14"
                        height="14"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="2"
                        aria-hidden="true"
                    >
                        <path d="M15 6l-6 6 6 6" />
                    </svg>
                </button>
                <button
                    type="button"
                    :class="BUTTON"
                    :disabled="!hasMore || listLoading"
                    aria-label="Next page"
                    @click="nextPage"
                >
                    <svg
                        width="14"
                        height="14"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="2"
                        aria-hidden="true"
                    >
                        <path d="M9 6l6 6-6 6" />
                    </svg>
                </button>
            </nav>
        </section>
        <EntryDetailModal v-if="inspecting" :uuid="inspecting" @close="inspecting = null" />
    </section>
</template>
