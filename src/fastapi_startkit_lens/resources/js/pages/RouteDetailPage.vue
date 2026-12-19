<script setup lang="ts">
import { errorMessage, fetchRequests, fetchRouteSummary } from '@lens/api'
import DurationChart from '@lens/components/DurationChart.vue'
import RequestsChart from '@lens/components/RequestsChart.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import { formatCount, formatMs, formatTimestamp, latencyClass } from '@lens/format'
import { navigate, requestPath, requestsPath } from '@lens/router'
import type { RequestRow, RouteKey, RouteSummary, StatusClass } from '@lens/types'
import { BUTTON, ERROR_BANNER, METHOD_CLASSES, type Range, RANGES, STATUS_CLASSES, statusClass } from '@lens/ui'
import { computed, ref, watch } from 'vue'

type DurationFilter = 'all' | 'avg' | 'p95'
type StatusFilter = 'all' | StatusClass

const props = defineProps<{ routeKey: RouteKey }>()

const DURATION_TABS: { value: DurationFilter; label: string }[] = [
    { value: 'all', label: 'View all' },
    { value: 'avg', label: '≥ AVG' },
    { value: 'p95', label: '≥ P95' },
]
const METHOD_BADGES: Record<string, string> = {
    POST: 'bg-success-soft text-success-fg',
    DELETE: 'bg-danger-soft text-danger-fg',
}
const TABLE_GRID =
    'grid min-w-[780px] grid-cols-[210px_90px_minmax(200px,1fr)_80px_100px_32px] items-center gap-x-4 px-5'
const NUM = 'text-right'
const SEARCH_DELAY_MS = 250

const range = ref<Range>('24H')
const user = ref<string | null>(null)
const search = ref('')
const durationFilter = ref<DurationFilter>('all')
const statusFilter = ref<StatusFilter>('all')
const summary = ref<RouteSummary | null>(null)
const rows = ref<RequestRow[]>([])
const total = ref(0)
const hasMore = ref(false)
const cursor = ref<number | undefined>()
const previousCursors = ref<(number | undefined)[]>([])
const loading = ref(false)
const error = ref('')
let latestSummary = 0
let latestList = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined

const title = computed(() => props.routeKey.route ?? 'Unmatched routes')
const totals = computed(() => summary.value?.totals ?? { count: 0, ok: 0, client_error: 0, server_error: 0 })
const userOptions = computed(() => {
    const ids = new Set(summary.value?.users ?? [])
    if (user.value) ids.add(user.value)
    return [...ids]
})
const statusTabs = computed<{ value: StatusFilter; label: string; count?: number }[]>(() => [
    { value: 'all', label: 'View all' },
    { value: 'ok', label: '1/2/3xx', count: totals.value.ok },
    { value: 'client_error', label: '4xx', count: totals.value.client_error },
    { value: 'server_error', label: '5xx', count: totals.value.server_error },
])
const minDurationMs = computed(() => {
    if (durationFilter.value === 'avg') return summary.value?.duration.avg ?? null
    if (durationFilter.value === 'p95') return summary.value?.duration.p95 ?? null
    return null
})
const requestCount = computed(() => `${formatCount(total.value)} ${total.value === 1 ? 'Request' : 'Requests'}`)

async function loadSummary() {
    const ticket = ++latestSummary
    try {
        const payload = await fetchRouteSummary(props.routeKey, range.value, user.value)
        if (ticket === latestSummary) summary.value = payload
    } catch (e) {
        if (ticket === latestSummary) error.value = errorMessage(e)
    }
}

async function loadRequests() {
    const ticket = ++latestList
    loading.value = true
    try {
        const page = await fetchRequests({
            range: range.value,
            route: props.routeKey,
            user: user.value,
            status: statusFilter.value === 'all' ? null : statusFilter.value,
            minDurationMs: minDurationMs.value,
            search: search.value,
            beforeId: cursor.value,
        })
        if (ticket !== latestList) return
        rows.value = page.entries
        hasMore.value = page.has_more
        if (page.total != null) total.value = page.total
    } catch (e) {
        if (ticket === latestList) error.value = errorMessage(e)
    } finally {
        if (ticket === latestList) loading.value = false
    }
}

function firstPage() {
    cursor.value = undefined
    previousCursors.value = []
    return loadRequests()
}

async function reload() {
    error.value = ''
    await loadSummary()
    await firstPage()
}

function nextPage() {
    const last = rows.value.at(-1)
    if (!hasMore.value || !last) return
    previousCursors.value = [...previousCursors.value, cursor.value]
    cursor.value = last.id
    loadRequests()
}

function previousPage() {
    if (!previousCursors.value.length) return
    cursor.value = previousCursors.value.at(-1)
    previousCursors.value = previousCursors.value.slice(0, -1)
    loadRequests()
}

function follow(event: MouseEvent, path: string) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    navigate(path)
}

watch([() => props.routeKey.method, () => props.routeKey.route, range, user], reload, { immediate: true })
watch([durationFilter, statusFilter], firstPage)
watch(search, () => {
    clearTimeout(searchTimer)
    searchTimer = setTimeout(firstPage, SEARCH_DELAY_MS)
})
</script>

<template>
    <section class="flex flex-col gap-6" :aria-busy="loading">
        <div class="flex flex-wrap items-end justify-between gap-4">
            <div class="flex min-w-0 flex-col gap-2">
                <nav class="text-[13px] text-muted" aria-label="Breadcrumb">
                    <a :href="requestsPath" class="hover:text-fg" @click="follow($event, requestsPath)">Requests</a>
                </nav>
                <h1 class="flex min-w-0 items-center gap-3 text-[28px] font-semibold tracking-[-0.02em]">
                    <span
                        class="rounded-md px-2 py-0.5 font-mono text-sm font-semibold"
                        :class="METHOD_BADGES[routeKey.method] ?? 'bg-surface-muted text-fg-2'"
                        >{{ routeKey.method }}</span
                    >
                    <span class="truncate">{{ title }}</span>
                </h1>
            </div>
            <div class="flex flex-wrap items-center gap-3">
                <label class="relative">
                    <span class="sr-only">Filter by user</span>
                    <select v-model="user" :class="BUTTON" class="h-9 appearance-none pr-8">
                        <option :value="null">All Users</option>
                        <option v-for="id in userOptions" :key="id" :value="id">user:{{ id }}</option>
                    </select>
                    <svg
                        class="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 text-muted"
                        width="12"
                        height="12"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="2"
                        aria-hidden="true"
                    >
                        <path d="M6 9l6 6 6-6" />
                    </svg>
                </label>
                <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
            </div>
        </div>

        <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <div class="grid grid-cols-2 gap-5 max-[1100px]:grid-cols-1">
            <RequestsChart :data="summary" :range="range" />
            <DurationChart :data="summary" :range="range" :threshold="summary?.threshold_ms ?? null" />
        </div>

        <section class="flex flex-col gap-3" aria-label="Route requests">
            <div class="flex flex-wrap items-center justify-between gap-3">
                <div class="flex items-center gap-2.5 text-lg font-semibold">
                    <svg
                        class="text-accent"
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
                    {{ requestCount }}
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
                            v-model="search"
                            type="search"
                            placeholder="Search requests"
                            class="min-w-0 grow bg-transparent text-[13px] text-fg outline-none placeholder:text-placeholder"
                        />
                    </label>
                    <SegmentedControl
                        v-model="durationFilter"
                        :options="DURATION_TABS"
                        label="Duration filter"
                        variant="tabs"
                    />
                    <SegmentedControl
                        v-model="statusFilter"
                        :options="statusTabs"
                        label="Status filter"
                        variant="tabs"
                    />
                </div>
            </div>

            <div
                class="overflow-x-auto rounded-[14px] border border-line bg-surface font-mono shadow-[0_1px_2px_var(--color-shadow)] transition-opacity"
                :class="{ 'opacity-60': loading }"
            >
                <div
                    :class="TABLE_GRID"
                    class="h-11 border-b border-line text-[11px] tracking-[0.06em] text-muted"
                    aria-hidden="true"
                >
                    <span>DATE</span>
                    <span>METHOD</span>
                    <span>DETAILS</span>
                    <span :class="NUM">STATUS</span>
                    <span :class="NUM">DURATION</span>
                    <span />
                </div>
                <a
                    v-for="row in rows"
                    :key="row.uuid"
                    :href="requestPath(row.uuid)"
                    :class="TABLE_GRID"
                    class="group h-12 border-b border-row-line text-[13px] text-fg last:border-b-0 hover:bg-surface-muted hover:text-fg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                    @click="follow($event, requestPath(row.uuid))"
                >
                    <span class="truncate">{{ formatTimestamp(row.created_at) }}</span>
                    <span :class="METHOD_CLASSES[row.method ?? ''] ?? 'text-fg-2'">{{ row.method ?? '—' }}</span>
                    <span class="flex min-w-0 items-center gap-2.5" :title="row.path ?? undefined">
                        <svg
                            class="shrink-0 text-muted"
                            width="14"
                            height="14"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            stroke-width="1.8"
                            stroke-linecap="round"
                            aria-hidden="true"
                        >
                            <circle cx="12" cy="12" r="9" />
                            <path
                                d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9s1.3-6.3 3.8-9z"
                            />
                        </svg>
                        <span class="truncate">{{ row.path ?? '—' }}</span>
                    </span>
                    <span :class="[NUM, STATUS_CLASSES[statusClass(row.status_code)]]" class="font-semibold">{{
                        row.status_code ?? '—'
                    }}</span>
                    <span :class="[NUM, latencyClass(row.duration_ms)]">{{ formatMs(row.duration_ms) }}</span>
                    <span
                        class="flex size-7 items-center justify-center rounded-md border border-line text-muted group-hover:text-fg"
                        aria-label="Open request"
                    >
                        <svg
                            width="12"
                            height="12"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            stroke-width="2"
                            stroke-linecap="round"
                            stroke-linejoin="round"
                            aria-hidden="true"
                        >
                            <path d="M7 17 17 7M8 7h9v9" />
                        </svg>
                    </span>
                </a>
                <div v-if="!rows.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">
                    {{ totals.count ? 'No requests match this filter.' : 'No requests recorded in this range.' }}
                </div>
            </div>
            <nav class="flex justify-center gap-2" aria-label="Pagination">
                <button
                    type="button"
                    :class="BUTTON"
                    :disabled="!previousCursors.length || loading"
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
                    :disabled="!hasMore || loading"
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
    </section>
</template>
