<script setup lang="ts">
import { errorMessage, fetchOutgoingDashboard } from '@lens/api'
import DurationChart from '@lens/components/DurationChart.vue'
import EntryDetailModal from '@lens/components/EntryDetailModal.vue'
import HealthPill from '@lens/components/HealthPill.vue'
import RequestsChart from '@lens/components/RequestsChart.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import TriggerChip from '@lens/components/outgoing/TriggerChip.vue'
import { formatCount, formatMs, formatShortDuration, formatTimestamp } from '@lens/format'
import { isPlainClick, outgoingCallPath } from '@lens/router'
import type { CallFilter, OutgoingCall, OutgoingDashboard } from '@lens/types'
import { CARD_LABEL, EMPTY, ERROR_BANNER, METHOD_CLASSES, PANEL, type Range, RANGES, SECTION_TITLE, STAT, STATUS_BADGE_CLASSES, statusClass } from '@lens/ui'
import { computed, ref, watch } from 'vue'

const TABS: { value: CallFilter; label: string }[] = [
    { value: 'all', label: 'All' },
    { value: 'errors', label: 'Errors' },
    { value: 'slow', label: 'Slow' },
]
const TABLE_GRID = 'grid min-w-[940px] grid-cols-[170px_72px_minmax(240px,1fr)_96px_minmax(180px,260px)_96px] items-center gap-x-3 px-5'
const NUM = 'text-right'

const range = ref<Range>('24H')
const filter = ref<CallFilter>('all')
const host = ref<string | null>(null)
const data = ref<OutgoingDashboard | null>(null)
const loading = ref(false)
const error = ref('')
const inspecting = ref<string | null>(null)
let latest = 0

async function load() {
    const ticket = ++latest
    loading.value = true
    error.value = ''
    try {
        const payload = await fetchOutgoingDashboard(range.value, filter.value)
        if (ticket === latest) data.value = payload
    } catch (e) {
        if (ticket === latest) error.value = errorMessage(e)
    } finally {
        if (ticket === latest) loading.value = false
    }
}

const slowMs = computed(() => data.value?.slow_ms ?? Number.POSITIVE_INFINITY)
const rows = computed(() => (data.value?.recent ?? []).filter((call) => !host.value || call.host === host.value))

const failed = (call: OutgoingCall) => call.status == null || call.status >= 500
const slow = (call: OutgoingCall) => call.duration_ms != null && call.duration_ms >= slowMs.value

function toggleHost(name: string) {
    host.value = host.value === name ? null : name
}

function open(event: MouseEvent, call: OutgoingCall) {
    if (!isPlainClick(event)) return
    event.preventDefault()
    inspecting.value = call.uuid
}

watch([range, filter], load, { immediate: true })
</script>

<template>
    <section class="flex flex-col gap-6" :aria-busy="loading">
        <div class="flex flex-wrap items-center justify-between gap-4">
            <h1 class="text-[28px] font-semibold tracking-[-0.02em]">Outgoing Requests</h1>
            <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
        </div>

        <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <div class="grid grid-cols-2 gap-5 transition-opacity max-[1100px]:grid-cols-1" :class="{ 'opacity-60': loading }">
            <RequestsChart :data="data" :range="range" title="CALLS" error-label="5XX · FAILED" />
            <DurationChart :data="data" :range="range" subject="call" />
        </div>

        <section class="flex flex-col gap-3" aria-label="Hosts">
            <div class="flex items-center justify-between gap-3">
                <h2 :class="SECTION_TITLE">Hosts</h2>
                <button v-if="host" type="button" class="cursor-pointer text-xs text-link hover:text-link-hover" @click="host = null">Show all hosts</button>
            </div>
            <div v-if="data?.hosts.length" class="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-4">
                <button
                    v-for="item in data.hosts"
                    :key="item.host"
                    type="button"
                    class="flex cursor-pointer flex-col gap-4 p-5 text-left hover:bg-surface-muted focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
                    :class="[PANEL, host === item.host ? 'ring-2 ring-accent' : '']"
                    :aria-pressed="host === item.host"
                    @click="toggleHost(item.host)"
                >
                    <span class="flex min-w-0 items-center justify-between gap-2">
                        <span class="truncate font-mono text-[13px] font-medium" :title="item.host">{{ item.host }}</span>
                        <HealthPill :health="item.health" />
                    </span>
                    <span class="grid grid-cols-3 gap-3">
                        <span class="flex flex-col gap-1">
                            <span :class="CARD_LABEL">CALLS</span>
                            <span :class="STAT">{{ formatCount(item.count) }}</span>
                        </span>
                        <span class="flex flex-col gap-1">
                            <span :class="CARD_LABEL">FAILED</span>
                            <span :class="[STAT, item.failed ? 'text-danger-fg' : '']">{{ formatCount(item.failed) }}</span>
                        </span>
                        <span class="flex flex-col gap-1">
                            <span :class="CARD_LABEL">P95</span>
                            <span :class="[STAT, item.p95_ms != null && item.p95_ms >= slowMs ? 'text-warn-fg' : '']">{{ formatShortDuration(item.p95_ms) }}</span>
                        </span>
                    </span>
                </button>
            </div>
            <p v-else :class="[PANEL, EMPTY]">No outgoing calls recorded in this range.</p>
        </section>

        <section class="flex flex-col gap-3" aria-label="Recent calls">
            <div class="flex flex-wrap items-center justify-between gap-3">
                <h2 :class="SECTION_TITLE">Recent calls<span v-if="host" class="font-mono text-sm font-normal text-muted"> · {{ host }}</span></h2>
                <SegmentedControl v-model="filter" :options="TABS" label="Call filter" variant="tabs" />
            </div>

            <div class="overflow-x-auto font-mono transition-opacity" :class="[PANEL, { 'opacity-60': loading }]" role="table">
                <div :class="TABLE_GRID" class="h-11 border-b border-line text-[11px] tracking-[0.06em] text-muted" role="row">
                    <span role="columnheader">TIME</span>
                    <span role="columnheader">METHOD</span>
                    <span role="columnheader">URL</span>
                    <span role="columnheader">STATUS</span>
                    <span role="columnheader">TRIGGERED BY</span>
                    <span role="columnheader" :class="NUM">DURATION</span>
                </div>
                <a
                    v-for="call in rows"
                    :key="call.uuid"
                    :href="outgoingCallPath(call.uuid)"
                    :class="[TABLE_GRID, failed(call) ? 'shadow-[inset_3px_0_0_var(--color-danger)]' : '']"
                    class="h-12 border-b border-row-line text-[13px] text-fg last:border-b-0 hover:bg-surface-muted hover:text-fg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                    role="row"
                    @click="open($event, call)"
                >
                    <span role="cell" class="font-sans text-xs text-muted">{{ formatTimestamp(call.created_at) }}</span>
                    <span role="cell" class="font-semibold" :class="METHOD_CLASSES[call.method ?? ''] ?? 'text-fg-2'">{{ call.method }}</span>
                    <span role="cell" class="min-w-0 truncate" :title="call.url ?? ''"><span class="text-muted">{{ call.host }}</span>{{ call.url_template }}</span>
                    <span role="cell">
                        <span v-if="call.status != null" class="rounded px-1.5 py-0.5 text-xs" :class="STATUS_BADGE_CLASSES[statusClass(call.status)]">{{ call.status }}</span>
                        <span v-else class="block truncate text-xs text-danger-fg" :title="call.error ?? ''">{{ call.error ?? 'failed' }}</span>
                    </span>
                    <span role="cell" class="flex min-w-0"><TriggerChip :trigger="call.trigger" /></span>
                    <span role="cell" :class="[NUM, slow(call) ? 'text-warn-fg' : '']">{{ formatMs(call.duration_ms) }}</span>
                </a>
                <div v-if="!rows.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">
                    {{ data?.totals.count ? 'No calls match this filter.' : 'No outgoing calls recorded in this range.' }}
                </div>
            </div>
        </section>
        <EntryDetailModal v-if="inspecting" :uuid="inspecting" @close="inspecting = null" />
    </section>
</template>
