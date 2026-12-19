<script setup lang="ts">
import { errorMessage, fetchJobClasses, fetchJobRuns, fetchJobsDashboard, fetchRetryable, retryFailedJobs } from '@lens/api'
import DurationChart from '@lens/components/DurationChart.vue'
import EntryDetailModal from '@lens/components/EntryDetailModal.vue'
import JobsChart from '@lens/components/JobsChart.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import { formatCount, formatMs, formatTimestamp, jobLatencyClass } from '@lens/format'
import { entryPath, isPlainClick } from '@lens/router'
import type { JobClass, JobFilter, JobRun, JobsDashboard, JobStatus, RequestsDashboard } from '@lens/types'
import { BUTTON, ERROR_BANNER, type Range, RANGES } from '@lens/ui'
import { computed, onBeforeUnmount, ref, watch } from 'vue'

const TABS: { value: JobFilter; label: string }[] = [
    { value: 'all', label: 'All' },
    { value: 'processed', label: 'Processed' },
    { value: 'failed', label: 'Failed' },
    { value: 'retrying', label: 'Retrying' },
]
const CLASS_GRID = 'grid min-w-[910px] grid-cols-[minmax(220px,1fr)_130px_100px_90px_90px_90px_170px] items-center gap-x-4 px-5'
const RUN_GRID =
    'grid min-w-[900px] grid-cols-[170px_110px_minmax(240px,1fr)_90px_130px_90px] items-center gap-x-4 px-5'
const NUM = 'text-right'
const SEARCH_DELAY_MS = 250
const STATUS_PILLS: Record<JobStatus, { classes: string; dot: string }> = {
    processed: { classes: 'bg-success-soft text-success-fg', dot: 'bg-bar-ok' },
    failed: { classes: 'bg-danger-soft text-danger-fg', dot: 'bg-danger' },
    retrying: { classes: 'bg-warn-soft text-warn-fg', dot: 'bg-warn' },
}

const range = ref<Range>('24H')
const tab = ref<JobFilter>('all')
const search = ref('')
const queue = ref('')
const data = ref<JobsDashboard | null>(null)
const classes = ref<JobClass[]>([])
const runs = ref<JobRun[]>([])
const total = ref(0)
const hasMore = ref(false)
const pending = ref(0)
const loadingMore = ref(false)
const retrying = ref(false)
const error = ref('')
const notice = ref('')
const inspecting = ref<string | null>(null)
let latestDashboard = 0
let latestRuns = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined

const loading = computed(() => pending.value > 0)
const totals = computed(() => data.value?.totals ?? { processed: 0, failed: 0 })
const classCount = computed(() => `${formatCount(classes.value.length)} job ${classes.value.length === 1 ? 'class' : 'classes'}`)
const queues = computed(() => [...new Set(classes.value.flatMap((item) => item.queues))].sort())
const runCount = computed(() => `${formatCount(total.value)} job ${total.value === 1 ? 'run' : 'runs'}`)
const durationData = computed<RequestsDashboard | null>(() => {
    const source = data.value
    if (!source) return null
    return {
        range: source.range,
        totals: { count: 0, ok: 0, client_error: 0, server_error: 0 },
        duration: source.duration,
        routes: [],
        buckets: source.buckets.map((bucket) => ({
            start: bucket.start,
            avg_ms: bucket.avg_ms,
            p95_ms: bucket.p95_ms,
            ok: bucket.processed,
            client_error: 0,
            server_error: bucket.failed,
        })),
    }
})

async function tracked<T>(work: Promise<T>): Promise<T> {
    pending.value++
    try {
        return await work
    } finally {
        pending.value--
    }
}

async function loadDashboard() {
    const ticket = ++latestDashboard
    try {
        const [payload, classList] = await Promise.all([fetchJobsDashboard(range.value), fetchJobClasses(range.value)])
        if (ticket !== latestDashboard) return
        data.value = payload
        classes.value = classList
    } catch (e) {
        if (ticket === latestDashboard) error.value = errorMessage(e)
    }
}

async function loadRuns(append: boolean) {
    const ticket = append ? latestRuns : ++latestRuns
    try {
        const page = await fetchJobRuns(range.value, tab.value, search.value, queue.value, append ? runs.value.at(-1)?.id : undefined)
        if (ticket !== latestRuns) return
        runs.value = append ? [...runs.value, ...page.entries] : page.entries
        hasMore.value = page.has_more
        if (page.total != null) total.value = page.total
    } catch (e) {
        if (ticket === latestRuns) error.value = errorMessage(e)
    }
}

function load() {
    error.value = ''
    notice.value = ''
    return tracked(Promise.all([loadDashboard(), loadRuns(false)]))
}

function reloadRuns() {
    error.value = ''
    return tracked(loadRuns(false))
}

async function loadMore() {
    if (loadingMore.value) return
    loadingMore.value = true
    await loadRuns(true)
    loadingMore.value = false
}

async function retryFailed() {
    retrying.value = true
    error.value = ''
    notice.value = ''
    try {
        const { count, batch } = await fetchRetryable(range.value, search.value, queue.value)
        if (!count) {
            notice.value = 'No failed jobs can be retried with this filter.'
            return
        }
        const matching = search.value.trim() ? ` matching "${search.value.trim()}"` : ''
        const scope = queue.value ? `${matching} on queue ${queue.value}` : matching
        const size = Math.min(count, batch)
        const limit = count > batch ? ` (${formatCount(count)} match; ${formatCount(batch)} are retried per click)` : ''
        if (!window.confirm(`Re-enqueue up to ${formatCount(size)} failed ${size === 1 ? 'job' : 'jobs'}${scope}${limit}?`)) return

        const result = await retryFailedJobs(range.value, search.value, queue.value)
        const skipped = result.skipped ? `, ${formatCount(result.skipped)} could not be replayed` : ''
        const more = result.capped ? ' More failed jobs remain; retry again to continue.' : ''
        notice.value = `Re-enqueued ${formatCount(result.retried)} failed ${result.retried === 1 ? 'job' : 'jobs'}${skipped}.${more}`
    } catch (e) {
        error.value = errorMessage(e)
    } finally {
        retrying.value = false
    }
}

function subtitle(run: JobRun): string | null {
    if (run.status === 'processed') return run.arguments
    const outcome = run.status === 'retrying' ? 'attempt failed' : 'gave up'
    const failure = [run.exception_class, run.error].filter(Boolean).join(': ') || 'error'
    return `${outcome} · ${failure}`
}

function open(event: MouseEvent, run: JobRun) {
    if (!isPlainClick(event)) return
    event.preventDefault()
    inspecting.value = run.uuid
}

onBeforeUnmount(() => clearTimeout(searchTimer))

watch(range, load, { immediate: true })
watch([tab, queue], reloadRuns)
watch(search, () => {
    clearTimeout(searchTimer)
    searchTimer = setTimeout(reloadRuns, SEARCH_DELAY_MS)
})
</script>

<template>
    <section class="flex flex-col gap-6" :aria-busy="loading">
        <div class="flex flex-wrap items-center justify-between gap-4">
            <h1 class="text-[28px] font-semibold tracking-[-0.02em]">Jobs</h1>
            <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
        </div>

        <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>
        <p v-if="notice" class="rounded-[10px] bg-success-soft px-4 py-3 text-[13px] text-success-fg" role="status">
            {{ notice }}
        </p>

        <div
            class="grid grid-cols-2 gap-5 transition-opacity max-[1100px]:grid-cols-1"
            :class="{ 'opacity-60': loading }"
        >
            <JobsChart :data="data" :range="range" />
            <DurationChart :data="durationData" :range="range" subject="job" />
        </div>

        <section class="flex flex-col gap-3" aria-label="Job classes">
            <div class="text-lg font-semibold">{{ classCount }}</div>
            <div
                class="overflow-x-auto rounded-[14px] border border-line bg-surface font-mono shadow-[0_1px_2px_var(--color-shadow)] transition-opacity"
                :class="{ 'opacity-60': loading }"
            >
                <div
                    :class="CLASS_GRID"
                    class="h-11 border-b border-line text-[11px] tracking-[0.06em] text-muted"
                    aria-hidden="true"
                >
                    <span>JOB</span>
                    <span>QUEUE</span>
                    <span :class="NUM">PROCESSED</span>
                    <span :class="NUM">FAILED</span>
                    <span :class="NUM">AVG</span>
                    <span :class="NUM">P95</span>
                    <span :class="NUM">LAST RUN</span>
                </div>
                <div
                    v-for="item in classes"
                    :key="item.name"
                    :class="CLASS_GRID"
                    class="h-12 border-b border-row-line text-[13px] last:border-b-0"
                >
                    <span class="truncate" :title="item.name">{{ item.name }}</span>
                    <span class="truncate text-fg-2" :title="item.queues.join(', ') || undefined">{{
                        item.queues.join(', ') || '—'
                    }}</span>
                    <span :class="NUM">{{ formatCount(item.processed) }}</span>
                    <span :class="NUM">
                        <span
                            v-if="item.failed > 0"
                            class="inline-flex items-center rounded-full bg-danger-soft px-2 py-0.5 text-danger-fg"
                            >{{ formatCount(item.failed) }}</span
                        >
                        <span v-else class="text-faint">0</span>
                    </span>
                    <span :class="NUM">{{ formatMs(item.avg_ms) }}</span>
                    <span :class="[NUM, jobLatencyClass(item.p95_ms)]">{{ formatMs(item.p95_ms) }}</span>
                    <span :class="NUM" class="font-sans text-xs text-muted">{{ formatTimestamp(item.last_run) }}</span>
                </div>
                <div v-if="!classes.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">
                    No jobs recorded in this range.
                </div>
            </div>
        </section>

        <section class="flex flex-col gap-3" aria-label="Job runs">
            <div class="flex flex-wrap items-center justify-between gap-3">
                <div class="text-lg font-semibold">{{ runCount }}</div>
                <div class="flex flex-wrap items-center gap-3 max-md:w-full">
                    <label
                        class="flex h-9 w-[276px] max-w-full items-center gap-2 rounded-[10px] border border-input-line bg-surface px-3 text-muted focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent max-md:w-full"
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
                        <span class="sr-only">Search job runs</span>
                        <input
                            v-model="search"
                            type="search"
                            placeholder="Search jobs"
                            class="min-w-0 grow bg-transparent text-[13px] text-fg outline-none placeholder:text-placeholder"
                        />
                    </label>
                    <label
                        class="flex h-9 items-center rounded-[10px] border border-input-line bg-surface px-2 text-[13px] focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent"
                    >
                        <span class="sr-only">Filter job runs by queue</span>
                        <select v-model="queue" class="bg-transparent text-fg outline-none">
                            <option value="">All queues</option>
                            <option v-for="name in queues" :key="name" :value="name">{{ name }}</option>
                        </select>
                    </label>
                    <SegmentedControl v-model="tab" :options="TABS" label="Job status filter" variant="tabs" />
                    <button type="button" :class="BUTTON" :disabled="retrying" @click="retryFailed">
                        {{ retrying ? 'Retrying…' : 'Retry failed' }}
                    </button>
                </div>
            </div>

            <div
                class="overflow-x-auto rounded-[14px] border border-line bg-surface font-mono shadow-[0_1px_2px_var(--color-shadow)] transition-opacity"
                :class="{ 'opacity-60': loading }"
            >
                <div
                    :class="RUN_GRID"
                    class="h-11 border-b border-line text-[11px] tracking-[0.06em] text-muted"
                    aria-hidden="true"
                >
                    <span>FINISHED</span>
                    <span>STATUS</span>
                    <span>JOB</span>
                    <span :class="NUM">ATTEMPT</span>
                    <span>QUEUE</span>
                    <span :class="NUM">DURATION</span>
                </div>
                <a
                    v-for="run in runs"
                    :key="run.uuid"
                    :href="entryPath(run)"
                    :class="RUN_GRID"
                    class="h-14 border-b border-row-line text-[13px] text-fg last:border-b-0 hover:bg-surface-muted hover:text-fg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                    @click="open($event, run)"
                >
                    <span class="font-sans text-xs text-muted">{{ formatTimestamp(run.created_at) }}</span>
                    <span>
                        <span
                            class="inline-flex items-center gap-[5px] rounded-full px-2 py-0.5 text-xs"
                            :class="STATUS_PILLS[run.status].classes"
                        >
                            <span class="size-1.5 rounded-full" :class="STATUS_PILLS[run.status].dot" />
                            {{ run.status }}
                        </span>
                    </span>
                    <span class="flex min-w-0 flex-col gap-0.5">
                        <span class="truncate" :title="run.name">{{ run.name }}</span>
                        <span
                            v-if="subtitle(run)"
                            class="truncate text-[11px]"
                            :class="run.status === 'processed' ? 'text-muted' : 'text-danger-fg'"
                            :title="subtitle(run) ?? undefined"
                            >{{ subtitle(run) }}</span
                        >
                    </span>
                    <span :class="[NUM, run.attempt > 1 ? 'text-warn-fg' : 'text-muted']"
                        >{{ run.attempt }} of {{ run.max_attempts }}</span
                    >
                    <span class="truncate text-fg-2" :title="run.queue ?? undefined">{{ run.queue ?? '—' }}</span>
                    <span :class="[NUM, jobLatencyClass(run.duration_ms)]">{{ formatMs(run.duration_ms) }}</span>
                </a>
                <div v-if="!runs.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">
                    No job runs match this filter.
                </div>
            </div>
            <div v-if="hasMore" class="flex justify-center">
                <button type="button" :class="BUTTON" :disabled="loadingMore" @click="loadMore">
                    {{ loadingMore ? 'Loading…' : 'Load more' }}
                </button>
            </div>
        </section>
        <EntryDetailModal v-if="inspecting" :uuid="inspecting" @close="inspecting = null" />
    </section>
</template>
