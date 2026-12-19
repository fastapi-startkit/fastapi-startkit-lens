<script setup lang="ts">
import { errorMessage, fetchJobsDashboard, fetchRequestsDashboard, fetchSlowQueries, fetchThresholds } from '@lens/api'
import DurationChart from '@lens/components/DurationChart.vue'
import ExceptionsCard from '@lens/components/dashboard/ExceptionsCard.vue'
import JobsCard from '@lens/components/dashboard/JobsCard.vue'
import KpiCard from '@lens/components/dashboard/KpiCard.vue'
import SlowestRoutes from '@lens/components/dashboard/SlowestRoutes.vue'
import SlowQueriesCard from '@lens/components/dashboard/SlowQueriesCard.vue'
import ThresholdsPanel from '@lens/components/dashboard/ThresholdsPanel.vue'
import RequestsChart from '@lens/components/RequestsChart.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import { config } from '@lens/config'
import { loadExceptionGroups } from '@lens/exceptionGroup'
import { formatCount, formatMs, SLOW_QUERY_MS } from '@lens/format'
import { listPath, navigate, requestsPath } from '@lens/router'
import type { ExceptionGroup, Health, JobsDashboard, RequestsDashboard, SlowQuery, Threshold } from '@lens/types'
import { BUTTON, ERROR_BANNER, type Range, RANGE_LABELS, RANGES, SECTION_TITLE } from '@lens/ui'
import { computed, ref, watch } from 'vue'

const P95_BUDGET_MS = 1000
const P95_FAILING_MS = 3000
const ERROR_RATE_WATCH = 0.01
const ERROR_RATE_FAILING = 0.05

const range = ref<Range>('24H')
const requests = ref<RequestsDashboard | null>(null)
const jobs = ref<JobsDashboard | null>(null)
const slowQueries = ref<SlowQuery[] | null>(null)
const exceptions = ref<ExceptionGroup[]>([])
const unresolved = ref(0)
const thresholds = ref<Threshold[] | null>(null)
const loading = ref(false)
const error = ref('')
let latest = 0

const context = [config.app_name, config.environment].filter(Boolean).join(', ')
const subtitle = computed(() => [RANGE_LABELS[range.value], context].filter(Boolean).join(' · '))

async function load() {
    const ticket = ++latest
    const window = range.value
    loading.value = true
    error.value = ''
    try {
        const [requestData, jobData, queryData, exceptionData, thresholdData] = await Promise.all([
            fetchRequestsDashboard(window),
            fetchJobsDashboard(window),
            fetchSlowQueries(window),
            loadExceptionGroups(window),
            fetchThresholds(window),
        ])
        if (ticket !== latest) return
        requests.value = requestData
        jobs.value = jobData
        slowQueries.value = queryData
        exceptions.value = exceptionData.groups
        unresolved.value = exceptionData.unresolved
        thresholds.value = thresholdData
    } catch (e) {
        if (ticket === latest) error.value = errorMessage(e)
    } finally {
        if (ticket === latest) loading.value = false
    }
}

async function reloadThresholds() {
    thresholds.value = await fetchThresholds(range.value).catch(() => thresholds.value)
}

const totals = computed(() => requests.value?.totals ?? { count: 0, ok: 0, client_error: 0, server_error: 0 })
const buckets = computed(() => requests.value?.buckets ?? [])
const errorRate = computed(() => (totals.value.count ? totals.value.server_error / totals.value.count : 0))
const routesOverBudget = computed(() => (requests.value?.routes ?? []).filter((route) => (route.p95_ms ?? 0) > P95_BUDGET_MS).length)
const p95 = computed(() => requests.value?.duration.p95 ?? null)

function healthOf(value: number, watch: number, failing: number): Health {
    if (value >= failing) return 'failing'
    return value >= watch ? 'watch' : 'healthy'
}

const kpis = computed(() => {
    const failedJobs = jobs.value?.totals.failed ?? null
    const mostFailing = jobs.value?.most_failing
    const hasRequests = totals.value.count > 0

    return [
        {
            label: 'Requests',
            value: formatCount(totals.value.count),
            detail: routesOverBudget.value ? `${routesOverBudget.value} ${routesOverBudget.value === 1 ? 'route' : 'routes'} over P95 budget` : 'All routes within P95 budget',
            health: hasRequests ? (routesOverBudget.value ? 'watch' : 'healthy') : null,
            trend: buckets.value.map((bucket) => bucket.ok + bucket.client_error + bucket.server_error),
        },
        {
            label: 'Error rate',
            value: `${(errorRate.value * 100).toFixed(2)}%`,
            detail: `${formatCount(totals.value.server_error)} × 5XX · ${formatCount(totals.value.client_error)} × 4XX`,
            health: hasRequests ? healthOf(errorRate.value, ERROR_RATE_WATCH, ERROR_RATE_FAILING) : null,
            trend: buckets.value.map((bucket) => {
                const count = bucket.ok + bucket.client_error + bucket.server_error
                return count ? bucket.server_error / count : null
            }),
        },
        {
            label: 'P95 duration',
            value: formatMs(p95.value),
            detail: `avg ${formatMs(requests.value?.duration.avg ?? null)} · max ${formatMs(requests.value?.duration.max ?? null)}`,
            health: p95.value == null ? null : healthOf(p95.value, P95_BUDGET_MS, P95_FAILING_MS),
            trend: buckets.value.map((bucket) => bucket.p95_ms ?? null),
        },
        {
            label: 'Failed jobs',
            value: failedJobs == null ? '—' : formatCount(failedJobs),
            detail: !jobs.value
                ? "Job statistics aren't aggregated yet"
                : !failedJobs || !mostFailing
                  ? 'No failures'
                  : mostFailing.count === failedJobs
                    ? `all in ${mostFailing.name}`
                    : `most in ${mostFailing.name}`,
            health: failedJobs == null ? null : failedJobs ? 'failing' : 'healthy',
            trend: (jobs.value?.buckets ?? []).map((bucket) => bucket.failed),
        },
    ] satisfies { label: string; value: string; detail: string; health: Health | null; trend: (number | null)[] }[]
})

watch(range, load, { immediate: true })
</script>

<template>
    <section class="flex flex-col gap-6" :aria-busy="loading">
        <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="flex flex-col gap-1">
                <h1 class="text-[28px] font-semibold tracking-[-0.02em]">Dashboard</h1>
                <p class="text-[13px] text-muted">{{ subtitle }}</p>
            </div>
            <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
        </div>

        <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <div class="grid grid-cols-4 gap-4 transition-opacity max-[1200px]:grid-cols-2 max-sm:grid-cols-1" :class="{ 'opacity-60': loading }">
            <KpiCard v-for="kpi in kpis" :key="kpi.label" v-bind="kpi" />
        </div>

        <div class="flex items-center justify-between">
            <h2 :class="SECTION_TITLE">Activity</h2>
            <a :href="requestsPath" :class="BUTTON" @click.prevent="navigate(requestsPath)">Requests ↗</a>
        </div>
        <div class="grid grid-cols-2 gap-5 transition-opacity max-[1100px]:grid-cols-1" :class="{ 'opacity-60': loading }">
            <RequestsChart :data="requests" :range="range" />
            <DurationChart :data="requests" :range="range" />
        </div>

        <div class="flex items-center justify-between">
            <h2 :class="SECTION_TITLE">Application</h2>
            <a :href="listPath('job')" :class="BUTTON" @click.prevent="navigate(listPath('job'))">Jobs ↗</a>
        </div>
        <div class="grid grid-cols-3 gap-5 transition-opacity max-[1100px]:grid-cols-1" :class="{ 'opacity-60': loading }">
            <ExceptionsCard :groups="exceptions" :unresolved="unresolved" />
            <JobsCard :jobs="jobs" />
            <SlowQueriesCard :queries="slowQueries" :slow-ms="SLOW_QUERY_MS" />
        </div>

        <div class="grid grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] gap-5 transition-opacity max-[1100px]:grid-cols-1" :class="{ 'opacity-60': loading }">
            <SlowestRoutes :routes="requests?.routes ?? []" />
            <ThresholdsPanel :thresholds="thresholds" @added="reloadThresholds" />
        </div>
    </section>
</template>
