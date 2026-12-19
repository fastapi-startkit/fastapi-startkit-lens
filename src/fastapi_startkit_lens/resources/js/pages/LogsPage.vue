<script setup lang="ts">
import { errorMessage, fetchLogRelated, fetchLogs, fetchLoggers, fetchLogsDashboard } from '@lens/api'
import DetailModal from '@lens/components/DetailModal.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import { formatCount, formatMinute, formatTimestamp } from '@lens/format'
import { entryPath, exceptionPath, isPlainClick, navigate, requestPath } from '@lens/router'
import type { LogLevel, LogRelated, LogRow, LogsDashboard } from '@lens/types'
import {
    BUTTON,
    CARD,
    CARD_LABEL,
    CHIP,
    ERROR_BANNER,
    HEADLINE,
    LEGEND,
    LEGEND_MARK,
    type Range,
    RANGES,
    STAT,
} from '@lens/ui'
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'

interface LevelStyle {
    key: 'debug' | 'info' | 'warning' | 'error'
    label: string
    bar: string
    pill: string
    text: string
    row: string
}

const LEVELS: Record<LogLevel, LevelStyle> = {
    DEBUG: { key: 'debug', label: 'Debug', bar: 'bg-bar-ok', pill: 'bg-span-neutral text-muted', text: 'text-muted', row: 'border-l-transparent' },
    INFO: { key: 'info', label: 'Info', bar: 'bg-time-db', pill: 'bg-tag-request text-tag-request-fg', text: 'text-tag-request-fg', row: 'border-l-transparent' },
    WARNING: { key: 'warning', label: 'Warning', bar: 'bg-warn', pill: 'bg-warn-soft text-warn-fg', text: 'text-warn-fg', row: 'border-l-warn' },
    ERROR: { key: 'error', label: 'Error', bar: 'bg-danger', pill: 'bg-danger-soft text-danger-fg', text: 'text-danger-fg', row: 'border-l-danger' },
}
const LEVEL_NAMES = Object.keys(LEVELS) as LogLevel[]
const STACK_ORDER = ['error', 'warning', 'info', 'debug'] as const
const TABLE_GRID = 'grid min-w-[860px] grid-cols-[170px_92px_190px_minmax(200px,1fr)_100px] items-center gap-x-4 border-l-2 pr-5 pl-4'
const FIND_SHORTCUT = /Mac|iPhone|iPad/.test(navigator.userAgent) ? '⌘K' : 'Ctrl K'
const SEARCH_DELAY_MS = 250
const POLL_MS = 5000

const range = ref<Range>('24H')
const search = ref('')
const levels = ref<LogLevel[]>([])
const logger = ref('')
const loggers = ref<string[]>([])
const searchInput = useTemplateRef<HTMLInputElement>('searchInput')
const data = ref<LogsDashboard | null>(null)
const rows = ref<LogRow[]>([])
const hasMore = ref(false)
const live = ref(true)
const pending = ref(0)
const loadingMore = ref(false)
const error = ref('')
const inspected = shallowRef<LogRow | null>(null)
const related = ref<Record<string, LogRelated | undefined>>({})
let latestDashboard = 0
let latestList = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined
let pollTimer: ReturnType<typeof setInterval> | undefined

const loading = computed(() => pending.value > 0)
const totals = computed(() => data.value?.totals ?? { total: 0, debug: 0, info: 0, warning: 0, error: 0 })
const empty = computed(() => (totals.value.total ? 'No logs match these filters.' : 'No logs recorded in this range.'))

const bars = computed(() => {
    const buckets = data.value?.buckets ?? []
    const peak = Math.max(0, ...buckets.map((bucket) => bucket.debug + bucket.info + bucket.warning + bucket.error))
    return buckets.map((bucket) =>
        STACK_ORDER.filter((key) => bucket[key] > 0).map((key) => ({
            key,
            height: `${(bucket[key] / peak) * 100}%`,
        })),
    )
})
const barClass = Object.fromEntries(Object.values(LEVELS).map((level) => [level.key, level.bar]))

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
        const payload = await fetchLogsDashboard(range.value)
        if (ticket === latestDashboard) data.value = payload
    } catch (e) {
        if (ticket === latestDashboard) error.value = errorMessage(e)
    }
}

async function loadLoggers() {
    try {
        loggers.value = await fetchLoggers(range.value)
    } catch (e) {
        error.value = errorMessage(e)
    }
}

function newestFirst(list: LogRow[]): LogRow[] {
    return [...list].sort((a, b) => (a.created_at === b.created_at ? b.id - a.id : a.created_at < b.created_at ? 1 : -1))
}

async function loadRows(mode: 'replace' | 'append' | 'refresh') {
    const ticket = mode === 'append' ? latestList : ++latestList
    try {
        const page = await fetchLogs(
            range.value,
            levels.value,
            logger.value,
            search.value,
            mode === 'append' ? rows.value.at(-1) : undefined,
        )
        if (ticket !== latestList) return
        if (mode === 'replace') {
            rows.value = page.entries
            hasMore.value = page.has_more
        } else if (mode === 'append') {
            rows.value = [...rows.value, ...page.entries]
            hasMore.value = page.has_more
        } else {
            const known = new Set(rows.value.map((row) => row.id))
            const fresh = page.entries.filter((row) => !known.has(row.id))
            if (rows.value.length && fresh.length === page.entries.length) {
                rows.value = page.entries
                hasMore.value = page.has_more
            } else {
                rows.value = newestFirst([...fresh, ...rows.value])
            }
        }
    } catch (e) {
        if (ticket === latestList) error.value = errorMessage(e)
    }
}

function load() {
    error.value = ''
    inspected.value = null
    return tracked(Promise.all([loadDashboard(), loadRows('replace'), loadLoggers()]))
}

function reloadRows() {
    error.value = ''
    inspected.value = null
    return tracked(loadRows('replace'))
}

async function loadMore() {
    if (loadingMore.value) return
    loadingMore.value = true
    await loadRows('append')
    loadingMore.value = false
}

function poll() {
    if (!live.value || document.hidden || loading.value || loadingMore.value) return
    void Promise.all([loadDashboard(), loadRows('refresh')])
}

function startPolling() {
    clearInterval(pollTimer)
    pollTimer = setInterval(poll, POLL_MS)
}

function resumeWhenVisible() {
    if (!document.hidden) poll()
}

function toggleLevel(level: LogLevel) {
    levels.value = levels.value.includes(level) ? levels.value.filter((name) => name !== level) : [...levels.value, level]
}

async function inspect(row: LogRow) {
    inspected.value = row
    if (related.value[row.uuid]) return
    try {
        related.value = { ...related.value, [row.uuid]: await fetchLogRelated(row.uuid) }
    } catch (e) {
        error.value = errorMessage(e)
    }
}

function go(event: MouseEvent, path: string) {
    if (!isPlainClick(event)) return
    event.preventDefault()
    inspected.value = null
    navigate(path)
}

function firstLine(message: string): string {
    return message.split('\n', 1)[0]
}

function contextLines(row: LogRow): string[] {
    const found = related.value[row.uuid]
    const lines: string[] = []
    if (found?.request?.route) lines.push(`route: ${found.request.route}`)
    if (found?.request?.status_code != null) lines.push(`status: ${found.request.status_code}`)
    if (found?.request?.user_id != null) lines.push(`user: ${found.request.user_id}`)
    for (const [key, value] of Object.entries(row.context ?? {})) {
        lines.push(`${key}: ${typeof value === 'string' ? value : JSON.stringify(value)}`)
    }
    if (row.file) lines.push(`at ${row.file}${row.line ? `:${row.line}` : ''}${row.function ? ` in ${row.function}` : ''}`)
    return lines
}

function focusSearchOnShortcut(event: KeyboardEvent) {
    if (!(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey || event.key.toLowerCase() !== 'k') return
    event.preventDefault()
    searchInput.value?.focus()
    searchInput.value?.select()
}

onMounted(() => {
    window.addEventListener('keydown', focusSearchOnShortcut)
    document.addEventListener('visibilitychange', resumeWhenVisible)
    startPolling()
})
onBeforeUnmount(() => {
    window.removeEventListener('keydown', focusSearchOnShortcut)
    document.removeEventListener('visibilitychange', resumeWhenVisible)
    clearTimeout(searchTimer)
    clearInterval(pollTimer)
})

watch(range, () => {
    logger.value = ''
    void load()
}, { immediate: true })
watch([levels, logger], reloadRows)
watch(search, () => {
    clearTimeout(searchTimer)
    searchTimer = setTimeout(reloadRows, SEARCH_DELAY_MS)
})
</script>

<template>
    <section class="flex flex-col gap-6" :aria-busy="loading">
        <div class="flex flex-wrap items-center justify-between gap-4">
            <div class="flex items-center gap-3">
                <h1 class="text-[28px] font-semibold tracking-[-0.02em]">Logs</h1>
                <button
                    type="button"
                    class="inline-flex h-6 cursor-pointer items-center gap-1.5 rounded-full px-2.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
                    :class="live ? 'bg-success-soft text-success-fg' : 'bg-span-neutral text-muted'"
                    :aria-pressed="live"
                    :title="live ? 'Pause live updates' : 'Resume live updates'"
                    @click="live = !live"
                >
                    <span class="size-1.5 rounded-full" :class="live ? 'bg-success' : 'bg-faint'" />
                    {{ live ? 'Live' : 'Paused' }}
                </button>
            </div>
            <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
        </div>

        <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <section :class="[CARD, { 'opacity-60': loading }]" class="transition-opacity" aria-label="Log entries">
            <div class="flex flex-wrap items-start justify-between gap-4">
                <div class="flex flex-col gap-2">
                    <div :class="CARD_LABEL">LOG ENTRIES</div>
                    <div :class="HEADLINE">{{ formatCount(totals.total) }}</div>
                </div>
                <div class="flex flex-wrap gap-6">
                    <div v-for="name in LEVEL_NAMES" :key="name" class="flex flex-col items-end gap-2">
                        <span :class="LEGEND" class="text-muted">
                            <span :class="[LEGEND_MARK, LEVELS[name].bar]" />{{ name }}
                        </span>
                        <span :class="STAT">{{ formatCount(totals[LEVELS[name].key]) }}</span>
                    </div>
                </div>
            </div>
            <div class="flex h-[132px] items-end gap-[5px]" role="img" :aria-label="`Log entries per interval, ${range}`">
                <div v-for="(segments, index) in bars" :key="index" class="flex h-full min-w-0 flex-1 flex-col justify-end">
                    <div
                        v-for="segment in segments"
                        :key="segment.key"
                        class="min-h-[3px] first:rounded-t-[2px]"
                        :class="barClass[segment.key]"
                        :style="{ height: segment.height }"
                    />
                </div>
            </div>
            <div class="flex justify-between font-mono text-[11px] text-muted">
                <span>{{ formatMinute(data?.range.start) }}</span><span>{{ formatMinute(data?.range.end) }}</span>
            </div>
        </section>

        <section class="flex flex-col gap-3" aria-label="Log list">
            <div class="flex flex-wrap items-center gap-3">
                <label
                    class="flex h-9 min-w-[240px] grow items-center gap-2 rounded-[10px] border border-input-line bg-surface px-3 text-muted focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent max-md:w-full"
                >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <circle cx="11" cy="11" r="7" />
                        <path d="M20 20l-4-4" />
                    </svg>
                    <span class="sr-only">Search logs</span>
                    <input
                        ref="searchInput"
                        v-model="search"
                        type="search"
                        maxlength="100"
                        placeholder="Search messages, loggers, request ids"
                        class="min-w-0 grow bg-transparent text-[13px] text-fg outline-none placeholder:text-placeholder"
                    />
                    <kbd class="font-mono text-[10px] text-faint">{{ FIND_SHORTCUT }}</kbd>
                </label>
                <div class="flex flex-wrap items-center gap-2" role="group" aria-label="Log levels">
                    <button
                        v-for="name in LEVEL_NAMES"
                        :key="name"
                        type="button"
                        class="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg border px-3 text-[13px] font-medium focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
                        :class="levels.includes(name) ? 'border-fg bg-fg text-bg' : 'border-line bg-surface text-fg-2 hover:text-fg'"
                        :aria-pressed="levels.includes(name)"
                        @click="toggleLevel(name)"
                    >
                        {{ LEVELS[name].label }}
                        <span class="font-mono text-[11px] tabular-nums opacity-70">{{ formatCount(totals[LEVELS[name].key]) }}</span>
                    </button>
                </div>
                <label class="flex items-center">
                    <span class="sr-only">Logger</span>
                    <select
                        v-model="logger"
                        class="h-9 max-w-[220px] cursor-pointer rounded-[10px] border border-input-line bg-surface px-3 text-[13px] text-fg-2 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
                    >
                        <option value="">All loggers</option>
                        <option v-for="name in loggers" :key="name" :value="name">{{ name }}</option>
                    </select>
                </label>
            </div>

            <div
                class="overflow-x-auto rounded-[14px] border border-line bg-surface font-mono shadow-[0_1px_2px_var(--color-shadow)] transition-opacity"
                :class="{ 'opacity-60': loading }"
            >
                <div :class="TABLE_GRID" class="h-11 border-b border-line border-l-transparent text-[11px] tracking-[0.06em] text-muted" aria-hidden="true">
                    <span>TIME</span>
                    <span>LEVEL</span>
                    <span>LOGGER</span>
                    <span>MESSAGE</span>
                    <span class="text-right">SOURCE</span>
                </div>
                <div v-for="row in rows" :key="row.uuid" class="border-b border-row-line last:border-b-0">
                    <button
                        type="button"
                        :class="[TABLE_GRID, LEVELS[row.level].row]"
                        class="h-11 w-full cursor-pointer text-left text-[13px] text-fg hover:bg-surface-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                        aria-haspopup="dialog"
                        @click="inspect(row)"
                    >
                        <span class="font-sans text-xs text-muted">{{ formatTimestamp(row.created_at) }}</span>
                        <span>
                            <span class="inline-flex rounded-full px-2 py-0.5 text-[10px] font-medium tracking-[0.06em]" :class="LEVELS[row.level].pill">{{ row.level }}</span>
                        </span>
                        <span class="truncate text-fg-2" :title="row.logger">{{ row.logger }}</span>
                        <span class="truncate" :title="row.message">{{ firstLine(row.message) }}</span>
                        <span class="text-right">
                            <span v-if="row.source" :class="CHIP">{{ row.source }}</span>
                        </span>
                    </button>
                </div>
                <div v-if="!rows.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">{{ empty }}</div>
            </div>
            <div v-if="hasMore" class="flex justify-center">
                <button type="button" :class="BUTTON" :disabled="loadingMore" @click="loadMore">
                    {{ loadingMore ? 'Loading…' : 'Load more' }}
                </button>
            </div>
        </section>
        <DetailModal v-if="inspected" close-label="Close log entry" @close="inspected = null">
            <template #title>
                <span class="inline-flex shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium tracking-[0.06em]" :class="LEVELS[inspected.level].pill">{{ inspected.level }}</span>
                <span class="truncate">{{ inspected.logger }}</span>
            </template>
            <template #subtitle>
                <span class="text-xs text-muted">{{ formatTimestamp(inspected.created_at) }}</span>
            </template>
            <div class="flex flex-col gap-4 font-sans">
                <pre class="m-0 overflow-x-auto rounded-[10px] bg-code p-4 font-mono text-xs/relaxed whitespace-pre-wrap text-code-fg">{{ [inspected.message, ...contextLines(inspected)].join('\n') }}</pre>
                <div class="flex flex-col gap-2">
                    <a
                        v-if="related[inspected.uuid]?.request"
                        :href="requestPath(related[inspected.uuid]!.request!.uuid)"
                        class="flex flex-col gap-0.5 rounded-[10px] border border-line bg-surface px-3.5 py-2.5 text-[13px] text-fg hover:text-fg"
                        @click="go($event, requestPath(related[inspected.uuid]!.request!.uuid))"
                    >
                        <span class="font-medium">Request<template v-if="related[inspected.uuid]!.request!.status_code != null"> · {{ related[inspected.uuid]!.request!.status_code }}</template></span>
                        <span class="truncate font-mono text-xs text-muted">{{ related[inspected.uuid]!.request!.method }} {{ related[inspected.uuid]!.request!.path }}</span>
                    </a>
                    <a
                        v-if="related[inspected.uuid]?.exception"
                        :href="exceptionPath(related[inspected.uuid]!.exception!.uuid)"
                        class="flex flex-col gap-0.5 rounded-[10px] border border-line bg-surface px-3.5 py-2.5 text-[13px] text-fg hover:text-fg"
                        @click="go($event, exceptionPath(related[inspected.uuid]!.exception!.uuid))"
                    >
                        <span class="font-medium">Exception</span>
                        <span class="truncate font-mono text-xs text-danger-fg">{{ related[inspected.uuid]!.exception!.class }}</span>
                    </a>
                    <a
                        v-if="related[inspected.uuid]?.job"
                        :href="entryPath({ type: 'job', uuid: related[inspected.uuid]!.job!.uuid })"
                        class="flex flex-col gap-0.5 rounded-[10px] border border-line bg-surface px-3.5 py-2.5 text-[13px] text-fg hover:text-fg"
                        @click="go($event, entryPath({ type: 'job', uuid: related[inspected.uuid]!.job!.uuid }))"
                    >
                        <span class="font-medium">Job<template v-if="related[inspected.uuid]!.job!.status"> · {{ related[inspected.uuid]!.job!.status }}</template></span>
                        <span class="truncate font-mono text-xs text-muted">{{ related[inspected.uuid]!.job!.name }}</span>
                    </a>
                    <span
                        v-if="related[inspected.uuid] && !related[inspected.uuid]!.request && !related[inspected.uuid]!.exception && !related[inspected.uuid]!.job"
                        class="text-xs text-muted"
                    >
                        No linked request, exception or job.
                    </span>
                </div>
            </div>
        </DetailModal>
    </section>
</template>
