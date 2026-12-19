<script setup lang="ts">
import { errorMessage, fetchQueriesDashboard, fetchQueryShapes } from '@lens/api'
import NPlusOneBanner from '@lens/components/queries/NPlusOneBanner.vue'
import QueriesChart from '@lens/components/queries/QueriesChart.vue'
import ShapeDetail from '@lens/components/queries/ShapeDetail.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import { formatCount, formatQueryMs, formatTotalTime } from '@lens/format'
import { isPlainClick, navigate, queryShapePath } from '@lens/router'
import type { QueriesDashboard, QueryShape, QueryShapePage, QueryShapeSort } from '@lens/types'
import { ERROR_BANNER, type Range, RANGES, SQL_VERB_CLASSES } from '@lens/ui'
import { computed, ref, watch } from 'vue'

const props = defineProps<{ shape: string | null }>()

const SORTS: { value: QueryShapeSort; label: string }[] = [
    { value: 'total', label: 'Total time' },
    { value: 'slowest', label: 'Slowest' },
    { value: 'calls', label: 'Most calls' },
]
const TABLE_GRID = 'grid items-center gap-x-4 px-5'
const COLUMNS = 'min-w-[760px] grid-cols-[minmax(260px,1fr)_90px_90px_100px_200px]'
const NUM = 'text-right'

const range = ref<Range>('24H')
const sort = ref<QueryShapeSort>('total')
const dashboard = ref<QueriesDashboard | null>(null)
const page = ref<QueryShapePage | null>(null)
const loadingDashboard = ref(false)
const loadingShapes = ref(false)
const error = ref('')
let latestDashboard = 0
let latestShapes = 0

async function loadDashboard() {
    const ticket = ++latestDashboard
    loadingDashboard.value = true
    try {
        const payload = await fetchQueriesDashboard(range.value)
        if (ticket === latestDashboard) dashboard.value = payload
    } catch (e) {
        if (ticket === latestDashboard) error.value = errorMessage(e)
    } finally {
        if (ticket === latestDashboard) loadingDashboard.value = false
    }
}

async function loadShapes() {
    const ticket = ++latestShapes
    loadingShapes.value = true
    try {
        const payload = await fetchQueryShapes(range.value, sort.value)
        if (ticket === latestShapes) page.value = payload
    } catch (e) {
        if (ticket === latestShapes) error.value = errorMessage(e)
    } finally {
        if (ticket === latestShapes) loadingShapes.value = false
    }
}

const shapes = computed(() => page.value?.shapes ?? [])
const shapeCount = computed(() => {
    const total = page.value?.total ?? 0
    return `${formatCount(total)} query ${total === 1 ? 'shape' : 'shapes'}`
})
const peakTotal = computed(() => Math.max(0, ...shapes.value.map((shape) => shape.total_ms)))
const tableGrid = [TABLE_GRID, COLUMNS]
const selectedSummary = computed(() => shapes.value.find((shape) => shape.family_hash === props.shape) ?? null)

function barWidth(shape: QueryShape): string {
    return peakTotal.value ? `${(shape.total_ms / peakTotal.value) * 100}%` : '0'
}

function leadingVerb(shape: QueryShape): string | null {
    const sql = (shape.sql ?? '').trimStart().toUpperCase()
    const verb = shape.verb?.toUpperCase()
    return verb && sql.startsWith(verb) && !/\w/.test(sql.charAt(verb.length)) ? verb : null
}

function sqlBody(shape: QueryShape): string {
    const sql = (shape.sql ?? '').trimStart()
    return sql.slice(leadingVerb(shape)?.length ?? 0)
}

function select(event: MouseEvent, familyHash: string | null) {
    if (!isPlainClick(event)) return
    event.preventDefault()
    navigate(queryShapePath(familyHash), { scroll: false })
}

function close() {
    navigate(queryShapePath(null), { scroll: false })
}

watch(
    range,
    () => {
        error.value = ''
        loadDashboard()
        loadShapes()
    },
    { immediate: true },
)
watch(sort, loadShapes)
</script>

<template>
    <section class="flex flex-col gap-6" :aria-busy="loadingDashboard || loadingShapes">
        <div class="flex flex-wrap items-center justify-between gap-4">
            <h1 class="text-[28px] font-semibold tracking-[-0.02em]">Queries</h1>
            <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
        </div>

        <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <div class="transition-opacity" :class="{ 'opacity-60': loadingDashboard }">
            <QueriesChart :data="dashboard" :range="range" />
        </div>

        <div v-if="dashboard?.n_plus_one.length" class="flex flex-col gap-3">
            <NPlusOneBanner
                v-for="(detection, index) in dashboard.n_plus_one"
                :key="`${detection.family_hash}:${detection.parent?.uuid ?? index}`"
                :detection="detection"
            />
        </div>

        <section class="flex flex-col gap-3" aria-label="Query shapes">
            <div class="flex flex-wrap items-center justify-between gap-3">
                <h2 class="text-lg font-semibold">{{ shapeCount }}</h2>
                <SegmentedControl v-model="sort" :options="SORTS" label="Sort query shapes" variant="tabs" />
            </div>

            <div
                class="overflow-x-auto rounded-[14px] border border-line bg-surface font-mono shadow-[0_1px_2px_var(--color-shadow)] transition-opacity"
                :class="{ 'opacity-60': loadingShapes }"
                role="table"
            >
                <div
                    :class="tableGrid"
                    class="h-11 border-b border-line text-[11px] tracking-[0.06em] text-muted"
                    role="row"
                >
                    <span role="columnheader">QUERY</span>
                    <span role="columnheader" :class="NUM">CALLS</span>
                    <span role="columnheader" :class="NUM">AVG</span>
                    <span role="columnheader" :class="NUM">MAX</span>
                    <span role="columnheader">TOTAL TIME</span>
                </div>
                <a
                    v-for="row in shapes"
                    :key="row.family_hash"
                    :href="queryShapePath(row.family_hash)"
                    :class="[tableGrid, row.family_hash === shape ? 'bg-row-selected' : 'hover:bg-surface-muted']"
                    class="h-12 border-b border-row-line text-[13px] text-fg last:border-b-0 hover:text-fg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                    role="row"
                    :aria-current="row.family_hash === shape ? 'true' : undefined"
                    @click="select($event, row.family_hash)"
                >
                    <span role="cell" class="truncate" :title="row.sql ?? undefined"
                        ><span
                            v-if="leadingVerb(row)"
                            :class="SQL_VERB_CLASSES[leadingVerb(row) ?? ''] ?? 'text-fg-2'"
                            >{{ leadingVerb(row) }}</span
                        >{{ sqlBody(row) }}</span
                    >
                    <span role="cell" :class="NUM" class="tabular-nums">{{
                        row.calls.toLocaleString('en-US')
                    }}</span>
                    <span role="cell" :class="NUM" class="tabular-nums">{{ formatQueryMs(row.avg_ms) }}</span>
                    <span role="cell" :class="[NUM, { 'text-warn-fg': row.slow }]" class="tabular-nums">{{
                        formatQueryMs(row.max_ms)
                    }}</span>
                    <span role="cell" class="flex items-center gap-3">
                        <span class="h-1.5 grow rounded-full bg-line-soft">
                            <span
                                class="block h-full rounded-full"
                                :class="row.slow ? 'bg-warn' : 'bg-faint'"
                                :style="{ width: barWidth(row) }"
                            />
                        </span>
                        <span class="w-14 shrink-0 text-right tabular-nums">{{
                            formatTotalTime(row.total_ms)
                        }}</span>
                    </span>
                </a>
                <div v-if="!shapes.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">
                    {{ loadingShapes ? 'Loading query shapes…' : 'No queries recorded in this range.' }}
                </div>
            </div>

            <ShapeDetail
                v-if="shape"
                :family-hash="shape"
                :range="range"
                :summary="selectedSummary"
                :connection="dashboard?.connection ?? 'database'"
                :slow-ms="dashboard?.slow_ms ?? null"
                @close="close"
            />
        </section>
    </section>
</template>
