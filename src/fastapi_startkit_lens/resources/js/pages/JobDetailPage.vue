<script setup lang="ts">
import { errorMessage, fetchJobDetail, retryJob } from '@lens/api'
import JobAttemptsCard from '@lens/components/job/JobAttemptsCard.vue'
import { formatMs, formatTimestamp, jobLatencyClass } from '@lens/format'
import { jobMarkdown } from '@lens/jobMarkdown'
import { exceptionPath, jobPath, jobsPath, navigate, requestPath } from '@lens/router'
import type { JobDetail } from '@lens/types'
import { BUTTON, CARD_LABEL, ERROR_BANNER, HEADLINE, PANEL, PRIMARY_BUTTON } from '@lens/ui'
import { computed, ref, watch } from 'vue'

const props = defineProps<{ uuid: string }>()

const COPIED_MS = 1500
const STATUS_PILLS = {
    processed: 'bg-success-soft text-success-fg',
    failed: 'bg-danger-soft text-danger-fg',
    retrying: 'bg-warn-soft text-warn-fg',
}
const RUN_GRID = 'grid min-w-[760px] grid-cols-[170px_110px_90px_minmax(200px,1fr)_100px] items-center gap-x-4 px-5'

const job = ref<JobDetail | null>(null)
const state = ref<'loading' | 'ready' | 'missing' | 'failed'>('loading')
const error = ref('')
const notice = ref('')
const copied = ref(false)
const retrying = ref(false)
const view = ref<'args' | 'kwargs'>('kwargs')
let latest = 0

const facts = computed(() => {
    const current = job.value
    if (!current) return []
    return [
        { label: 'Task', value: current.name },
        { label: 'Connection', value: current.connection },
        { label: 'Max tries', value: current.max_attempts ? String(current.max_attempts) : null },
        { label: 'Timeout', value: current.timeout != null ? `${current.timeout}s` : null },
        { label: 'Worker', value: current.hostname },
    ].filter((fact) => fact.value)
})
const payload = computed(() => (job.value?.payload ? JSON.stringify(job.value.payload[view.value], null, 2) : null))
const retryHint = computed(() => {
    if (job.value?.retried_at) return 'This job was already re-enqueued'
    return job.value?.retryable ? undefined : 'This job cannot be retried'
})

async function load() {
    const ticket = ++latest
    state.value = 'loading'
    error.value = ''
    notice.value = ''
    try {
        const detail = await fetchJobDetail(props.uuid)
        if (ticket !== latest) return
        job.value = detail
        state.value = detail ? 'ready' : 'missing'
    } catch (e) {
        if (ticket !== latest) return
        error.value = errorMessage(e)
        state.value = 'failed'
    }
}

async function copyForAi() {
    if (!job.value) return
    await navigator.clipboard.writeText(jobMarkdown(job.value))
    copied.value = true
    setTimeout(() => (copied.value = false), COPIED_MS)
}

async function retry() {
    const current = job.value
    if (!current || !window.confirm(`Re-enqueue ${current.name}?`)) return
    retrying.value = true
    error.value = ''
    notice.value = ''
    try {
        await retryJob(current.uuid)
        job.value = { ...current, retryable: false, retried_at: new Date().toISOString() }
        notice.value = 'Job re-enqueued.'
    } catch (e) {
        error.value = errorMessage(e)
    } finally {
        retrying.value = false
    }
}

function open(event: MouseEvent, path: string) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    navigate(path)
}

watch(() => props.uuid, load, { immediate: true })
</script>

<template>
    <section class="flex flex-col gap-5" :aria-busy="state === 'loading'">
        <nav class="flex items-center gap-2 text-[13px] text-muted" aria-label="Breadcrumb">
            <a :href="jobsPath" class="hover:text-fg" @click.prevent="navigate(jobsPath)">Jobs</a>
            <span aria-hidden="true">/</span>
            <span class="truncate font-mono text-fg-2">{{ job?.name ?? uuid }}</span>
        </nav>

        <p v-if="state === 'loading'" class="py-6 text-muted">Loading job…</p>
        <div v-else-if="state === 'missing'" class="flex flex-col gap-2 py-6">
            <h1 class="text-lg font-semibold">Job not found</h1>
            <p class="text-muted">No job entry exists with id <code class="font-mono">{{ uuid }}</code>. It may have been pruned.</p>
        </div>
        <p v-else-if="state === 'failed'" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <template v-else-if="job">
            <div class="flex flex-wrap items-start justify-between gap-4">
                <div class="flex min-w-0 flex-wrap items-center gap-3">
                    <h1 class="font-mono text-2xl font-semibold tracking-[-0.01em] wrap-anywhere">{{ job.name }}</h1>
                    <span class="rounded-full px-2.5 py-0.5 text-xs" :class="STATUS_PILLS[job.status]">{{ job.status }}</span>
                    <span class="rounded-full border border-line px-2.5 py-0.5 font-mono text-xs text-muted">{{ job.attempt }} of {{ job.max_attempts }} attempts</span>
                </div>
                <div class="flex flex-wrap items-center gap-2">
                    <button type="button" :class="BUTTON" @click="copyForAi">{{ copied ? 'Copied' : 'Copy for AI' }}</button>
                    <button type="button" :class="PRIMARY_BUTTON" :disabled="!job.retryable || retrying" :title="retryHint" @click="retry">
                        {{ retrying ? 'Retrying…' : 'Retry job' }}
                    </button>
                </div>
            </div>

            <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>
            <p v-if="notice" class="rounded-[10px] bg-success-soft px-4 py-3 text-[13px] text-success-fg" role="status">{{ notice }}</p>

            <div v-if="job.exception" class="flex flex-wrap items-center justify-between gap-3 rounded-[10px] bg-danger-soft px-4 py-3 text-[13px] text-danger-fg">
                <span class="min-w-0 wrap-anywhere">
                    <span class="font-mono font-semibold">{{ job.exception.class ?? 'Error' }}</span>
                    <span v-if="job.exception.message">: {{ job.exception.message }}</span>
                </span>
                <a
                    v-if="job.exception.uuid"
                    :href="exceptionPath(job.exception.uuid)"
                    class="shrink-0 font-medium text-danger-fg underline"
                    @click="open($event, exceptionPath(job.exception.uuid))"
                    >View exception</a
                >
            </div>

            <div class="grid grid-cols-4 gap-5 max-[1100px]:grid-cols-2 max-md:grid-cols-1">
                <section :class="PANEL" class="flex flex-col gap-3 p-5" aria-label="Total run time">
                    <span :class="CARD_LABEL">TOTAL RUN TIME</span>
                    <span :class="[HEADLINE, jobLatencyClass(job.total_ms)]">{{ formatMs(job.total_ms) }}</span>
                </section>
                <section :class="PANEL" class="flex flex-col gap-3 p-5" aria-label="Attempts">
                    <span :class="CARD_LABEL">ATTEMPTS</span>
                    <span :class="HEADLINE">{{ job.attempts.length }}</span>
                    <span v-if="job.failed_attempts" class="text-xs text-danger-fg">{{ job.failed_attempts }} failed</span>
                </section>
                <section :class="PANEL" class="flex flex-col gap-3 p-5" aria-label="Queue">
                    <span :class="CARD_LABEL">QUEUE</span>
                    <span :class="HEADLINE" class="truncate">{{ job.queue ?? '—' }}</span>
                </section>
                <section :class="PANEL" class="flex flex-col gap-3 p-5" aria-label="Last attempt">
                    <span :class="CARD_LABEL">LAST ATTEMPT</span>
                    <span class="text-base font-medium tabular-nums">{{ formatTimestamp(job.last_attempt_at) }}</span>
                </section>
            </div>

            <div class="grid grid-cols-2 gap-5 max-[1100px]:grid-cols-1">
                <section :class="PANEL" class="flex flex-col gap-3 p-5" aria-label="Job">
                    <h2 class="text-base font-semibold">Job</h2>
                    <dl class="flex flex-col gap-2 font-mono text-xs">
                        <div v-for="fact in facts" :key="fact.label" class="flex items-baseline gap-2">
                            <dt class="shrink-0 text-muted">{{ fact.label }}</dt>
                            <span class="min-w-4 grow border-b border-dotted border-line" aria-hidden="true" />
                            <dd class="min-w-0 truncate text-right" :title="fact.value ?? undefined">{{ fact.value }}</dd>
                        </div>
                        <div v-if="job.dispatched_from" class="flex items-baseline gap-2">
                            <dt class="shrink-0 text-muted">Dispatched from</dt>
                            <span class="min-w-4 grow border-b border-dotted border-line" aria-hidden="true" />
                            <dd class="min-w-0 truncate text-right">
                                <a
                                    :href="requestPath(job.dispatched_from.uuid)"
                                    class="text-accent"
                                    @click="open($event, requestPath(job.dispatched_from.uuid))"
                                    >{{ job.dispatched_from.method }} {{ job.dispatched_from.path }}</a
                                >
                            </dd>
                        </div>
                        <div v-if="job.status === 'failed'" class="flex items-baseline gap-2">
                            <dt class="shrink-0 text-muted">Failed at</dt>
                            <span class="min-w-4 grow border-b border-dotted border-line" aria-hidden="true" />
                            <dd class="text-danger-fg">{{ formatTimestamp(job.finished_at) }}</dd>
                        </div>
                    </dl>
                </section>

                <section :class="PANEL" class="flex flex-col gap-3 p-5" aria-label="Payload">
                    <div class="flex items-center justify-between gap-3">
                        <h2 class="text-base font-semibold">Payload</h2>
                        <div class="flex rounded-lg border border-line p-0.5 font-mono text-xs" role="group" aria-label="Payload view">
                            <button
                                v-for="option in ['args', 'kwargs'] as const"
                                :key="option"
                                type="button"
                                class="cursor-pointer rounded-md px-2.5 py-0.5"
                                :class="view === option ? 'bg-nav-active text-fg' : 'text-muted hover:text-fg'"
                                :aria-pressed="view === option"
                                @click="view = option"
                            >
                                {{ option }}
                            </button>
                        </div>
                    </div>
                    <pre v-if="payload" class="max-h-72 overflow-auto rounded-lg bg-surface-muted p-3 font-mono text-xs">{{ payload }}</pre>
                    <p v-else class="text-[13px] text-muted">No payload was recorded for this job.</p>
                    <p class="text-[11px] text-muted">Identifiers, emails, tokens and long values are masked.</p>
                </section>
            </div>

            <JobAttemptsCard :attempts="job.attempts" />

            <section :class="PANEL" aria-label="Recent runs of this job">
                <h2 class="border-b border-line px-5 py-4 text-base font-semibold">Recent runs of this job</h2>
                <div class="overflow-x-auto font-mono">
                    <div :class="RUN_GRID" class="h-10 border-b border-line text-[11px] tracking-[0.06em] text-muted" aria-hidden="true">
                        <span>FINISHED</span>
                        <span>STATUS</span>
                        <span class="text-right">ATTEMPTS</span>
                        <span>PAYLOAD</span>
                        <span class="text-right">DURATION</span>
                    </div>
                    <a
                        v-for="run in job.recent_runs"
                        :key="run.uuid"
                        :href="jobPath(run.uuid)"
                        :class="[RUN_GRID, run.current ? 'bg-row-selected' : 'hover:bg-surface-muted']"
                        class="h-12 border-b border-row-line text-[13px] text-fg last:border-b-0"
                        @click="open($event, jobPath(run.uuid))"
                    >
                        <span class="font-sans text-xs text-muted">{{ formatTimestamp(run.created_at) }}</span>
                        <span><span class="rounded-full px-2 py-0.5 text-xs" :class="STATUS_PILLS[run.status]">{{ run.status }}</span></span>
                        <span class="text-right text-muted">{{ run.attempt }} of {{ run.max_attempts }}</span>
                        <span class="truncate text-muted" :title="run.arguments ?? undefined">{{ run.arguments ?? '—' }}</span>
                        <span class="text-right" :class="run.status === 'failed' ? 'text-danger-fg' : jobLatencyClass(run.duration_ms)">{{ formatMs(run.duration_ms) }}</span>
                    </a>
                </div>
            </section>
        </template>
    </section>
</template>
