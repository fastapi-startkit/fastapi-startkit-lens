<script setup lang="ts">
import { formatPercent, formatPrecise, formatSpanDuration, SLOW_QUERY_MS } from '@lens/format'
import { axisTicks, flattenSpans, kindName, type SpanFilter, timeBreakdown } from '@lens/spans'
import type { Span, SpanKind, TimedQuery } from '@lens/types'
import { PANEL, STATUS_BADGE_CLASSES, statusClass } from '@lens/ui'
import { computed, nextTick, ref, useTemplateRef } from 'vue'

const props = defineProps<{ spans: Span[]; queries: TimedQuery[]; totalMs: number; timed: boolean; selected: string | null; statusCode: number | null }>()
const emit = defineEmits<{ select: [id: string] }>()

const FILTERS: { value: SpanFilter; label: string; swatch: string }[] = [
    { value: 'lifecycle', label: 'Lifecycle', swatch: 'bg-control' },
    { value: 'queries', label: 'Queries', swatch: 'bg-time-db' },
    { value: 'cache', label: 'Cache', swatch: 'bg-time-cache' },
    { value: 'outgoing', label: 'HTTP out', swatch: 'bg-time-app' },
]
const LABEL_CLASSES: Partial<Record<SpanKind, string>> = { request: 'text-success-fg', outgoing: 'text-warn-fg' }
const BAR_CLASSES = {
    request: 'border-span-request-line bg-span-request',
    query: 'border-span-query-line bg-span-query',
    outgoing: 'border-span-slow-line bg-span-slow',
    slow: 'border-span-slow-line bg-span-slow',
    neutral: 'border-span-neutral-line bg-span-neutral',
}
const LATE_START_SHARE = 0.6

const visible = ref(new Set<SpanFilter>(['lifecycle', 'queries', 'cache', 'outgoing']))
const collapsed = ref(new Set<string>())
const zoom = ref(1)
const root = useTemplateRef<HTMLElement>('root')

const rows = computed(() => flattenSpans(props.spans, props.queries, { collapsed: collapsed.value, visible: visible.value, slowMs: SLOW_QUERY_MS }))
const ticks = computed(() => axisTicks(props.totalMs))
const breakdown = computed(() => timeBreakdown(props.spans, props.totalMs))
const segments = computed(() =>
    [
        { key: 'Database', value: breakdown.value.database, swatch: 'bg-time-db' },
        { key: 'App & framework', value: breakdown.value.app, swatch: 'bg-time-app' },
        { key: 'Cache', value: breakdown.value.cache, swatch: 'bg-time-cache', optional: true },
        { key: 'HTTP out', value: breakdown.value.outgoing, swatch: 'bg-span-slow-line', optional: true },
    ].filter((segment) => !segment.optional || segment.value > 0),
)
const allCollapsed = computed(() => props.spans.filter((span) => span.parent === null).every((span) => collapsed.value.has(span.id)))

const position = (ms: number) => `${props.totalMs ? Math.min((ms / props.totalMs) * 100, 100) : 0}%`

const formatAxis = (ms: number) => (ms === 0 ? '0ms' : formatSpanDuration(ms))
const AXIS_END_SHARE = 0.9
const share = (ms: number) => (props.totalMs ? Math.min((ms / props.totalMs) * 100, 100) : 0)
const endsAxis = (ms: number) => share(ms) > AXIS_END_SHARE * 100
const startsLate = (span: Span) => props.totalMs > 0 && (span.start_ms ?? 0) / props.totalMs > LATE_START_SHARE

function toggleFilter(filter: SpanFilter) {
    const next = new Set(visible.value)
    if (next.has(filter)) next.delete(filter)
    else next.add(filter)
    visible.value = next
}

function toggleSpan(id: string) {
    const next = new Set(collapsed.value)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    collapsed.value = next
}

function toggleAll() {
    collapsed.value = allCollapsed.value ? new Set() : new Set(props.spans.filter((span) => span.parent === null).map((span) => span.id))
}

async function focusSpan(id: string) {
    await nextTick()
    const row = [...(root.value?.querySelectorAll<HTMLElement>('[data-span-row]') ?? [])].find((element) => element.dataset.spanRow === id)
    row?.focus()
}

defineExpose({ focusSpan })

function barClass(span: Span, slow: boolean): string {
    if (slow) return BAR_CLASSES.slow
    if (span.kind === 'request') return BAR_CLASSES.request
    if (span.kind === 'outgoing') return BAR_CLASSES.outgoing
    return span.kind === 'query' ? BAR_CLASSES.query : BAR_CLASSES.neutral
}
</script>

<template>
    <section ref="root" :class="PANEL" aria-label="Timeline">
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
            <div class="flex items-baseline gap-3">
                <h2 class="text-base font-semibold">Timeline</h2>
                <input v-model.number="zoom" type="range" min="1" max="8" step="0.5" class="w-28 accent-accent" aria-label="Zoom timeline" />
                <span class="font-mono text-xs text-muted">{{ spans.length }} spans · {{ formatPrecise(totalMs) }}</span>
            </div>
            <div class="flex flex-wrap items-center gap-2">
                <span class="text-xs text-muted">Show</span>
                <button
                    v-for="filter in FILTERS"
                    :key="filter.value"
                    type="button"
                    class="inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-md border px-2.5 text-xs"
                    :class="visible.has(filter.value) ? 'border-line bg-surface-muted text-fg' : 'border-line-soft text-faint'"
                    :aria-pressed="visible.has(filter.value)"
                    @click="toggleFilter(filter.value)"
                >
                    <span class="size-2 rounded-sm" :class="filter.swatch" />{{ filter.label }}
                </button>
                <button type="button" class="ml-1 h-7 cursor-pointer rounded-md border border-line px-2.5 text-xs text-fg-2 hover:text-fg" @click="toggleAll">
                    {{ allCollapsed ? 'Expand all' : 'Collapse all' }}
                </button>
            </div>
        </div>

        <div class="flex flex-col gap-2 border-b border-line px-5 py-4">
            <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span class="text-muted">Where the time went</span>
                <span class="flex flex-wrap gap-4 font-mono text-[11px] text-muted">
                    <span v-for="segment in segments" :key="segment.key" class="flex items-center gap-1.5">
                        <span class="size-2 rounded-sm" :class="segment.swatch" />{{ segment.key }} {{ formatPrecise(segment.value) }} · {{ formatPercent(segment.value, totalMs) }}
                    </span>
                </span>
            </div>
            <div class="flex h-2 gap-0.5 overflow-hidden rounded-full bg-line-soft" role="img" aria-label="Share of request time by category">
                <span v-for="segment in segments" :key="segment.key" :class="segment.swatch" :style="{ width: position(segment.value) }" />
            </div>
        </div>

        <div class="overflow-x-auto" role="table" aria-label="Spans">
            <div class="flex min-w-full" :style="{ width: `${zoom * 100}%` }">
                <div class="sticky left-0 z-10 w-[300px] shrink-0 border-r border-line bg-surface" role="rowgroup">
                    <div class="h-10 border-b border-line" role="row" />
                    <div
                        v-for="row in rows"
                        :key="row.span.id"
                        class="flex h-[42px] cursor-pointer items-center gap-2 overflow-hidden px-5 font-mono text-xs"
                        :class="selected === row.span.id ? 'bg-row-selected shadow-[inset_3px_0_0_var(--color-accent)]' : 'hover:bg-surface-muted'"
                        :style="{ paddingLeft: `${20 + row.depth * 16}px` }"
                        role="row"
                        :aria-selected="selected === row.span.id"
                        :data-span-row="row.span.id"
                        tabindex="0"
                        @click="emit('select', row.span.id)"
                        @keydown.enter.prevent="emit('select', row.span.id)"
                        @keydown.space.prevent="emit('select', row.span.id)"
                    >
                        <button
                            v-if="row.hasChildren"
                            type="button"
                            class="flex size-4 shrink-0 cursor-pointer items-center justify-center text-muted hover:text-fg"
                            :aria-label="collapsed.has(row.span.id) ? 'Expand span' : 'Collapse span'"
                            :aria-expanded="!collapsed.has(row.span.id)"
                            @click.stop="toggleSpan(row.span.id)"
                        >
                            <svg class="transition-transform" :class="{ '-rotate-90': collapsed.has(row.span.id) }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
                                <path d="M6 9l6 6 6-6" />
                            </svg>
                        </button>
                        <span v-else class="size-2.5 shrink-0 rounded-full border-[1.5px]" :class="row.slow ? 'border-warn' : row.span.kind === 'query' ? 'border-time-db' : row.span.kind === 'exception' ? 'border-danger' : row.span.kind === 'outgoing' ? 'border-warn' : 'border-faint'" />
                        <span class="shrink-0 font-semibold uppercase" :class="row.slow ? 'text-warn-fg' : (LABEL_CLASSES[row.span.kind] ?? 'text-fg')">{{ kindName(row.span.kind) }}</span>
                        <span class="truncate text-muted" :title="row.span.label">{{ row.span.label }}</span>
                    </div>
                </div>

                <div class="relative min-w-0 flex-1" role="rowgroup">
                    <div class="relative h-10 border-b border-line font-mono text-[11px] text-muted" role="row">
                        <span v-for="tick in ticks" :key="tick" class="absolute top-1/2 -translate-y-1/2" :class="endsAxis(tick) ? 'pr-1.5' : 'pl-1.5'" :style="endsAxis(tick) ? { right: `${100 - share(tick)}%` } : { left: position(tick) }">{{ formatAxis(tick) }}</span>
                    </div>
                    <span v-for="tick in ticks" :key="`grid-${tick}`" class="pointer-events-none absolute bottom-0 top-10 w-px bg-row-line" :style="{ left: position(tick) }" />
                    <div
                        v-for="row in rows"
                        :key="row.span.id"
                        class="relative h-[42px] cursor-pointer"
                        :class="selected === row.span.id ? 'bg-row-selected' : 'hover:bg-surface-muted'"
                        role="row"
                        @click="emit('select', row.span.id)"
                    >
                        <span
                            v-if="row.span.start_ms != null"
                            class="absolute top-1/2 h-8 min-w-1 -translate-y-1/2 rounded-[6px] border"
                            :class="barClass(row.span, row.slow)"
                            :style="{ left: position(row.span.start_ms), width: position(row.span.duration_ms) }"
                        >
                            <span
                                class="absolute top-1/2 flex -translate-y-1/2 items-center gap-2 px-2 font-mono text-[11px] whitespace-nowrap text-fg-2"
                                :class="startsLate(row.span) ? 'right-0' : 'left-0'"
                            >
                                <span class="font-semibold text-fg uppercase">{{ kindName(row.span.kind) }}</span>
                                <span v-if="row.span.kind === 'request' && statusCode" class="rounded px-1.5" :class="STATUS_BADGE_CLASSES[statusClass(statusCode)]">{{ statusCode }}</span>
                                <span>{{ formatSpanDuration(row.span.duration_ms) }}</span>
                                <span class="text-muted">{{ row.span.label }}</span>
                            </span>
                        </span>
                        <span v-else class="absolute top-1/2 left-3 -translate-y-1/2 font-mono text-[11px] text-faint">offset not recorded</span>
                    </div>
                </div>
            </div>
        </div>
        <p v-if="!timed" class="border-t border-line px-5 py-3 text-xs text-muted">
            Lifecycle spans and query offsets aren't recorded for this request, so queries are listed without positions.
        </p>
    </section>
</template>
