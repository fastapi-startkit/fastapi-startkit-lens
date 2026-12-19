<script setup lang="ts">
import SpanDetailModal from '@lens/components/request/SpanDetailModal.vue'
import { formatPrecise, formatTimestamp } from '@lens/format'
import { entryPath } from '@lens/router'
import { attemptSpanDetail } from '@lens/spanDetail'
import { axisTicks } from '@lens/spans'
import type { AttemptSpan, JobAttempt } from '@lens/types'
import { LEGEND, LEGEND_MARK, PANEL } from '@lens/ui'
import { computed, ref, shallowRef } from 'vue'

const props = defineProps<{ attempts: JobAttempt[] }>()

const GRID = 'grid grid-cols-[minmax(220px,300px)_minmax(0,1fr)_88px] items-center'
const KINDS = {
    query: { label: 'QUERY', legend: 'QUERY', swatch: 'bg-span-query-line', bar: 'border-span-query-line bg-span-query', text: 'text-fg' },
    outgoing: { label: 'HTTP OUT', legend: 'OUTGOING', swatch: 'bg-time-app', bar: 'border-span-slow-line bg-span-slow', text: 'text-warn-fg' },
    exception: { label: 'EXCEPTION', legend: 'EXCEPTION', swatch: 'bg-danger', bar: 'border-danger bg-danger-soft', text: 'text-danger-fg' },
}

const STATUS = {
    processed: { bar: 'bg-bar-ok', pill: 'bg-success-soft text-success-fg', text: '' },
    retrying: { bar: 'bg-warn', pill: 'bg-warn-soft text-warn-fg', text: 'text-warn-fg' },
    failed: { bar: 'bg-danger', pill: 'bg-danger-soft text-danger-fg', text: 'text-danger-fg' },
}

const open = ref(new Set<number>())
const inspected = shallowRef<{ detail: ReturnType<typeof attemptSpanDetail>; totalMs: number; row: HTMLElement } | null>(null)
const longest = computed(() => Math.max(1, ...props.attempts.map((attempt) => attempt.duration_ms)))

function toggle(number: number) {
    const next = new Set(open.value)
    if (!next.delete(number)) next.add(number)
    open.value = next
}

function scale(attempt: JobAttempt): number {
    return Math.max(1, attempt.duration_ms, ...attempt.spans.map((span) => (span.start_ms ?? 0) + span.duration_ms))
}

function position(value: number, total: number): string {
    return `${Math.min(100, Math.max(0, (value / total) * 100))}%`
}

function ticks(attempt: JobAttempt): number[] {
    return axisTicks(scale(attempt))
}

function inspect(event: Event, span: AttemptSpan, attempt: JobAttempt) {
    inspected.value = {
        detail: attemptSpanDetail(span, entryPath({ type: span.kind, uuid: span.id })),
        totalMs: scale(attempt),
        row: event.currentTarget as HTMLElement,
    }
}

function closeInspector() {
    inspected.value?.row.focus()
    inspected.value = null
}

function detail(span: AttemptSpan): string {
    if (span.kind === 'exception') return span.start_ms == null ? '' : `+${formatPrecise(span.start_ms)}`
    return formatPrecise(span.duration_ms)
}
</script>

<template>
    <section :class="PANEL" aria-label="Attempts">
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
            <div class="flex items-baseline gap-3">
                <h2 class="text-base font-semibold">Attempts</h2>
                <span class="text-xs text-muted">each attempt on its own time scale</span>
            </div>
            <div class="flex flex-wrap gap-4 text-muted">
                <span v-for="(kind, key) in KINDS" :key="key" :class="LEGEND">
                    <span :class="[LEGEND_MARK, kind.swatch]" />{{ kind.legend }}
                </span>
            </div>
        </div>

        <div v-for="attempt in attempts" :key="attempt.number" class="border-b border-row-line last:border-b-0">
            <button
                type="button"
                class="grid w-full cursor-pointer grid-cols-[minmax(160px,220px)_minmax(0,1fr)_110px_88px] items-center gap-x-4 px-5 py-3 text-left font-mono text-xs hover:bg-surface-muted max-md:grid-cols-[1fr_auto]"
                :aria-expanded="open.has(attempt.number)"
                @click="toggle(attempt.number)"
            >
                <span class="flex items-center gap-2">
                    <svg class="transition-transform" :class="{ '-rotate-90': !open.has(attempt.number) }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
                    <span class="font-semibold">Attempt {{ attempt.number }}</span>
                    <span class="text-muted">{{ formatTimestamp(attempt.started_at) }}</span>
                </span>
                <span class="h-2 overflow-hidden rounded-full bg-line-soft max-md:hidden" aria-hidden="true">
                    <span
                        class="block h-full rounded-full"
                        :class="STATUS[attempt.status].bar"
                        :style="{ width: position(attempt.duration_ms, longest) }"
                    />
                </span>
                <span
                    class="w-fit rounded-full px-2 py-0.5 max-md:hidden"
                    :class="STATUS[attempt.status].pill"
                    >{{ attempt.status }}</span
                >
                <span class="text-right tabular-nums" :class="STATUS[attempt.status].text">{{ formatPrecise(attempt.duration_ms) }}</span>
            </button>

            <div v-if="open.has(attempt.number)" class="overflow-x-auto border-t border-row-line">
                <p v-if="attempt.exception_class || attempt.error" class="border-b border-row-line bg-danger-soft px-5 py-2.5 font-mono text-xs break-words text-danger-fg">
                    <span class="font-semibold">{{ attempt.exception_class ?? 'Error' }}</span><template v-if="attempt.error">: {{ attempt.error }}</template>
                </p>
                <div v-if="attempt.spans.length" class="min-w-[760px]" role="table" :aria-label="`Attempt ${attempt.number} spans`">
                    <div :class="GRID" class="h-9 border-b border-line px-5 font-mono text-[11px] tracking-[0.06em] text-muted" role="row">
                        <span role="columnheader">SPAN</span>
                        <span class="relative h-full" role="columnheader">
                            <span v-for="tick in ticks(attempt)" :key="tick" class="absolute top-1/2 -translate-y-1/2 pl-1.5" :style="{ left: position(tick, scale(attempt)) }">{{ tick }}ms</span>
                        </span>
                        <span class="text-right" role="columnheader">DURATION</span>
                    </div>
                    <div
                        v-for="span in attempt.spans"
                        :key="span.id"
                        :class="GRID"
                        class="min-h-[38px] cursor-pointer border-b border-row-line px-5 last:border-b-0 hover:bg-surface-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                        role="row"
                        tabindex="0"
                        :aria-label="`Inspect ${KINDS[span.kind].label} ${span.label}`"
                        @click="inspect($event, span, attempt)"
                        @keydown.enter.prevent="inspect($event, span, attempt)"
                        @keydown.space.prevent="inspect($event, span, attempt)"
                    >
                        <span class="flex min-w-0 items-center gap-2 py-2 font-mono text-xs" role="cell">
                            <span class="shrink-0 font-semibold" :class="KINDS[span.kind].text">{{ KINDS[span.kind].label }}</span>
                            <span class="truncate text-muted" :title="span.label">{{ span.label }}</span>
                        </span>
                        <span class="relative h-6" role="cell">
                            <span v-for="tick in ticks(attempt)" :key="tick" class="absolute inset-y-[-8px] w-px bg-row-line" :style="{ left: position(tick, scale(attempt)) }" />
                            <template v-if="span.start_ms != null">
                                <span
                                    v-if="span.kind === 'exception'"
                                    class="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rotate-45 bg-danger"
                                    :style="{ left: position(span.start_ms, scale(attempt)) }"
                                />
                                <span
                                    v-else
                                    class="absolute top-1/2 h-4 min-w-1 -translate-y-1/2 rounded-[4px] border"
                                    :class="KINDS[span.kind].bar"
                                    :style="{ left: position(span.start_ms, scale(attempt)), width: position(span.duration_ms, scale(attempt)) }"
                                />
                            </template>
                            <span v-else class="absolute top-1/2 -translate-y-1/2 font-mono text-[11px] text-faint">offset not recorded</span>
                        </span>
                        <span class="text-right font-mono text-xs tabular-nums" role="cell">
                            {{ detail(span) }}
                            <span v-if="span.kind === 'outgoing' && span.status" class="block text-[11px] text-muted">{{ span.status }}</span>
                        </span>
                    </div>
                </div>
                <p v-if="attempt.spans_truncated" class="border-t border-row-line bg-warn-soft px-5 py-2.5 text-xs text-warn-fg">
                    This attempt recorded more spans than can be shown; the earliest {{ attempt.spans.length }} are listed.
                </p>
                <p v-else-if="!attempt.spans.length" class="px-5 py-4 text-[13px] text-muted">No queries, outgoing requests or exceptions were recorded for this attempt.</p>
            </div>
        </div>

        <SpanDetailModal
            v-if="inspected"
            :span="inspected.detail.span"
            :query="inspected.detail.query"
            :total-ms="inspected.totalMs"
            scope="attempt"
            @close="closeInspector"
        />
    </section>
</template>
