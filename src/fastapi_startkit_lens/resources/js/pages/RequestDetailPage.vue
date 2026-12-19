<script setup lang="ts">
import { errorMessage, fetchEntry } from '@lens/api'
import ComparisonCard from '@lens/components/request/ComparisonCard.vue'
import HttpMessageCard from '@lens/components/request/HttpMessageCard.vue'
import SpanDetailModal from '@lens/components/request/SpanDetailModal.vue'
import TimelineCard from '@lens/components/request/TimelineCard.vue'
import { formatPrecise, formatTimestamp } from '@lens/format'
import { databaseMs, loadRequestContext } from '@lens/requestContext'
import { navigate, requestPath, requestsPath } from '@lens/router'
import { buildSpans } from '@lens/spans'
import type { Entry, RequestContent, RequestContext } from '@lens/types'
import { CARD_LABEL, ERROR_BANNER, PANEL, STATUS_BADGE_CLASSES, statusClass } from '@lens/ui'
import { computed, ref, useTemplateRef, watch } from 'vue'

const props = defineProps<{ uuid: string }>()

const STATUS_TEXT: Record<number, string> = { 200: 'OK', 201: 'Created', 204: 'No Content', 301: 'Moved', 302: 'Found', 304: 'Not Modified', 400: 'Bad Request', 401: 'Unauthorized', 403: 'Forbidden', 404: 'Not Found', 405: 'Not Allowed', 422: 'Unprocessable', 429: 'Too Many Requests', 500: 'Server Error', 502: 'Bad Gateway', 503: 'Unavailable' }
const NAV_BUTTON = 'flex size-9 cursor-pointer items-center justify-center rounded-lg border border-line bg-surface text-fg-2 hover:text-fg disabled:cursor-not-allowed disabled:opacity-40'

const entry = ref<Entry | null>(null)
const context = ref<RequestContext | null>(null)
const state = ref<'loading' | 'ready' | 'missing' | 'failed'>('loading')
const error = ref('')
const selected = ref<string | null>(null)
const inspecting = ref(false)
const timeline = useTemplateRef<InstanceType<typeof TimelineCard>>('timeline')
const contextFailed = ref(false)
let latest = 0

const EMPTY_CONTEXT: RequestContext = { previous: null, next: null, queries: [], exceptions: [], outgoing: [], comparison: null }

const content = computed(() => (entry.value?.content ?? {}) as RequestContent)
const queries = computed(() => context.value?.queries ?? [])
const built = computed(() => buildSpans(content.value, queries.value, context.value?.exceptions ?? [], context.value?.outgoing ?? []))
const totalMs = computed(() => content.value.duration_ms ?? 0)
const target = computed(() => content.value.route ?? content.value.path ?? '/')
const routeLabel = computed(() => `${content.value.method ?? ''} ${target.value}`.trim())
const slowCount = computed(() => queries.value.filter((query) => query.slow).length)
const selectedSpan = computed(() => built.value.spans.find((span) => span.id === selected.value) ?? null)
const selectedQuery = computed(() => queries.value.find((query) => `query-${query.uuid}` === selected.value) ?? null)

const status = computed(() => {
    const code = content.value.status_code ?? 0
    return { label: `${code} ${STATUS_TEXT[code] ?? ''}`.trim(), tone: STATUS_BADGE_CLASSES[statusClass(code)] }
})

const databaseStat = computed(() => {
    if (!context.value || contextFailed.value) return { label: 'DATABASE', value: '—', detail: '', wraps: false }
    const count = queries.value.length
    return { label: 'DATABASE', value: formatPrecise(databaseMs(queries.value)), detail: `${count} ${count === 1 ? 'query' : 'queries'}`, wraps: false }
})

const stats = computed(() => [
    { label: 'DURATION', value: formatPrecise(content.value.duration_ms), detail: '', wraps: false },
    databaseStat.value,
    { label: 'USER', value: content.value.user_id == null ? 'guest' : `user:${content.value.user_id}`, detail: '', wraps: false },
    { label: 'HANDLER', value: content.value.handler ?? '—', detail: '', wraps: false },
    { label: 'RECORDED', value: formatTimestamp(entry.value?.created_at), detail: '', wraps: true },
])

function defaultSelection(): string | null {
    const slowest = [...queries.value].filter((query) => query.slow).sort((a, b) => (b.duration_ms ?? 0) - (a.duration_ms ?? 0))[0]
    return slowest ? `query-${slowest.uuid}` : (built.value.spans[0]?.id ?? null)
}

async function load(uuid: string) {
    const ticket = ++latest
    state.value = 'loading'
    entry.value = null
    context.value = null
    contextFailed.value = false
    selected.value = null
    inspecting.value = false
    error.value = ''
    try {
        const loaded = await fetchEntry(uuid)
        if (ticket !== latest) return
        if (loaded?.type !== 'request') {
            state.value = 'missing'
            return
        }
        entry.value = loaded
        state.value = 'ready'
        const loadedContext = await loadRequestContext(loaded)
        if (ticket !== latest) return
        context.value = loadedContext
        selected.value = defaultSelection()
    } catch (e) {
        if (ticket !== latest) return
        error.value = errorMessage(e)
        state.value = entry.value ? 'ready' : 'failed'
        context.value = entry.value ? EMPTY_CONTEXT : null
        contextFailed.value = true
    }
}

const go = (uuid: string | null | undefined) => uuid && navigate(requestPath(uuid))

function inspect(id: string) {
    selected.value = id
    inspecting.value = true
}

function closeInspector() {
    inspecting.value = false
    if (selected.value) timeline.value?.focusSpan(selected.value)
}

watch(() => props.uuid, load, { immediate: true })
</script>

<template>
    <section class="flex flex-col gap-5" :aria-busy="state === 'loading'">
        <nav class="flex items-center gap-2 text-[13px] text-muted" aria-label="Breadcrumb">
            <a :href="requestsPath" class="hover:text-fg" @click.prevent="navigate(requestsPath)">Requests</a>
            <span aria-hidden="true">/</span>
            <span class="truncate text-fg-2">{{ routeLabel || uuid }}</span>
        </nav>

        <p v-if="state === 'loading'" class="py-6 text-muted">Loading request…</p>
        <div v-else-if="state === 'missing'" class="flex flex-col gap-2 py-6">
            <h1 class="text-lg font-semibold">Request not found</h1>
            <p class="text-muted">No request entry exists with id <code class="font-mono">{{ uuid }}</code>. It may have been pruned.</p>
        </div>
        <p v-else-if="state === 'failed'" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <template v-else>
            <div class="flex flex-wrap items-center justify-between gap-3">
                <div class="flex min-w-0 flex-wrap items-center gap-3">
                    <span class="rounded-md bg-surface-muted px-2 py-1 font-mono text-xs font-semibold">{{ content.method }}</span>
                    <h1 class="truncate font-mono text-2xl font-semibold">{{ target }}</h1>
                    <span class="rounded-full px-2.5 py-0.5 font-mono text-xs" :class="status.tone">{{ status.label }}</span>
                    <span v-if="slowCount" class="rounded-full bg-warn-soft px-2.5 py-0.5 font-mono text-xs text-warn-fg">
                        {{ slowCount }} slow {{ slowCount === 1 ? 'query' : 'queries' }}
                    </span>
                </div>
                <div class="flex gap-2">
                    <button type="button" :class="NAV_BUTTON" aria-label="Previous request" :disabled="!context?.previous" @click="go(context?.previous)">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M15 18l-6-6 6-6" /></svg>
                    </button>
                    <button type="button" :class="NAV_BUTTON" aria-label="Next request" :disabled="!context?.next" @click="go(context?.next)">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 18l6-6-6-6" /></svg>
                    </button>
                </div>
            </div>

            <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

            <dl :class="PANEL" class="grid grid-cols-5 max-[1100px]:grid-cols-3 max-sm:grid-cols-1">
                <div v-for="stat in stats" :key="stat.label" class="flex min-w-0 flex-col gap-1.5 border-line px-5 py-4 not-last:border-r max-[1100px]:border-r-0">
                    <dt :class="CARD_LABEL">{{ stat.label }}</dt>
                    <dd class="flex items-baseline gap-1.5 font-mono">
                        <span :class="stat.wraps ? 'text-sm/snug font-medium' : 'truncate text-lg font-medium'" :title="stat.value">{{ stat.value }}</span>
                        <span v-if="stat.detail" class="shrink-0 text-xs text-muted">· {{ stat.detail }}</span>
                    </dd>
                </div>
            </dl>

            <HttpMessageCard :content="content" :status-label="status.label" />

            <p v-if="!context" class="py-6 text-muted">Loading timeline…</p>
            <template v-else>
                <TimelineCard ref="timeline" :spans="built.spans" :status-code="content.status_code ?? null" :queries="queries" :total-ms="totalMs" :timed="built.timed" :selected="selected" @select="inspect" />
                <SpanDetailModal v-if="inspecting && selectedSpan" :span="selectedSpan" :query="selectedQuery" :total-ms="totalMs" @close="closeInspector" />
                <ComparisonCard :comparison="context.comparison" :label="routeLabel" />
            </template>
        </template>
    </section>
</template>
