<script setup lang="ts">
import { errorMessage, fetchOutgoingCall } from '@lens/api'
import BodyBlock from '@lens/components/http/BodyBlock.vue'
import HeaderRows from '@lens/components/http/HeaderRows.vue'
import { formatPrecise, formatShortDuration, formatTimestamp } from '@lens/format'
import { curlCommand, formatBytes, masked, timingSegments, timingSummary, triggerLabel, triggerPath } from '@lens/outgoing'
import { navigate, outgoingCallPath, outgoingPath } from '@lens/router'
import type { OutgoingDetail } from '@lens/types'
import { BUTTON, CARD, CARD_LABEL, ERROR_BANNER, LEGEND, LEGEND_MARK, METHOD_CLASSES, PANEL, STATUS_BADGE_CLASSES, statusClass } from '@lens/ui'
import { computed, ref, watch } from 'vue'

const props = defineProps<{ uuid: string }>()

const COPIED_MS = 1500
const TRIGGER_NOUNS = { request: 'request', job: 'job', schedule: 'run' }

const call = ref<OutgoingDetail | null>(null)
const state = ref<'loading' | 'ready' | 'missing' | 'failed'>('loading')
const error = ref('')
const copied = ref(false)
let latest = 0

const content = computed(() => call.value?.content ?? null)
const failed = computed(() => content.value != null && (content.value.status == null || content.value.status >= 500))
const statusLabel = computed(() => content.value?.status ?? content.value?.error?.class ?? '—')
const statusTone = computed(() => (content.value?.status == null ? STATUS_BADGE_CLASSES.server_error : STATUS_BADGE_CLASSES[statusClass(content.value.status)]))
const slow = computed(() => (content.value?.duration_ms ?? 0) >= (call.value?.slow_ms ?? Number.POSITIVE_INFINITY))

const trigger = computed(() => call.value?.trigger ?? null)
const triggerLink = computed(() => triggerPath(trigger.value))
const triggerAttempt = computed(() => {
    const current = trigger.value
    return current?.attempt != null && current.max_attempts != null ? `attempt ${current.attempt} of ${current.max_attempts}` : ''
})

const stats = computed(() => {
    const current = content.value
    if (!current) return []
    return [
        { label: 'DURATION', value: formatPrecise(current.duration_ms), tone: slow.value ? 'text-warn-fg' : '' },
        { label: 'STATUS', value: String(statusLabel.value), tone: failed.value ? 'text-danger-fg' : '' },
        { label: 'REQUEST SIZE', value: formatBytes(current.request_size), tone: '' },
        { label: 'RESPONSE SIZE', value: formatBytes(current.response_size), tone: '' },
        { label: 'CLIENT', value: current.client ?? '—', tone: '' },
    ]
})

const segments = computed(() => timingSegments(content.value?.timing ?? null, content.value?.duration_ms ?? 0))
const summary = computed(() => timingSummary(content.value?.timing ?? null, content.value?.duration_ms ?? 0))

const recent = computed(() => call.value?.recent ?? [])
const longest = computed(() => Math.max(1, ...recent.value.map((item) => item.duration_ms ?? 0)))

async function load() {
    const ticket = ++latest
    state.value = 'loading'
    error.value = ''
    try {
        const detail = await fetchOutgoingCall(props.uuid)
        if (ticket !== latest) return
        call.value = detail
        state.value = detail ? 'ready' : 'missing'
    } catch (e) {
        if (ticket !== latest) return
        error.value = errorMessage(e)
        state.value = 'failed'
    }
}

async function copyCurl() {
    if (!content.value) return
    await navigator.clipboard.writeText(curlCommand(content.value))
    copied.value = true
    setTimeout(() => (copied.value = false), COPIED_MS)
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
            <a :href="outgoingPath" class="hover:text-fg" @click="open($event, outgoingPath)">Outgoing Requests</a>
            <span aria-hidden="true">/</span>
            <span class="truncate font-mono text-fg-2">{{ content?.host ?? uuid }}</span>
        </nav>

        <p v-if="state === 'loading'" class="py-6 text-muted">Loading call…</p>
        <div v-else-if="state === 'missing'" class="flex flex-col gap-2 py-6">
            <h1 class="text-lg font-semibold">Call not found</h1>
            <p class="text-muted">No outgoing request exists with id <code class="font-mono">{{ uuid }}</code>. It may have been pruned.</p>
        </div>
        <p v-else-if="state === 'failed'" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <template v-else-if="call && content">
            <div class="flex flex-wrap items-start justify-between gap-4">
                <div class="flex min-w-0 flex-col gap-3">
                    <div class="flex min-w-0 flex-wrap items-center gap-3">
                        <span class="rounded-md border border-line px-2 py-0.5 font-mono text-sm font-semibold" :class="METHOD_CLASSES[content.method] ?? 'text-fg-2'">{{ content.method }}</span>
                        <h1 class="min-w-0 font-mono text-lg font-semibold wrap-anywhere">{{ masked(content.url) }}</h1>
                        <span class="rounded-full px-2.5 py-0.5 font-mono text-xs" :class="statusTone">{{ statusLabel }}</span>
                        <span v-if="call.slowest_today" class="rounded-full bg-warn-soft px-2.5 py-0.5 text-xs text-warn-fg">Slowest call to this host today</span>
                    </div>
                    <p class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted">
                        <template v-if="trigger">
                            <span class="rounded bg-surface-muted px-1.5 py-px font-mono text-[10px] font-semibold tracking-[0.06em] text-fg-2">{{ trigger.type.toUpperCase() }}</span>
                            <span class="font-mono text-fg-2">{{ trigger.name }}</span>
                            <span v-if="triggerAttempt">{{ triggerAttempt }}</span>
                            <span aria-hidden="true">·</span>
                        </template>
                        <span v-else>Not linked to a request or job ·</span>
                        <span>{{ formatTimestamp(call.created_at) }}</span>
                        <template v-if="trigger && triggerLink">
                            <span aria-hidden="true">·</span>
                            <a :href="triggerLink" class="text-link hover:text-link-hover" @click="open($event, triggerLink)">View {{ TRIGGER_NOUNS[trigger.type] }} ↗</a>
                        </template>
                    </p>
                </div>
                <button type="button" :class="BUTTON" @click="copyCurl">{{ copied ? 'Copied' : 'Copy as cURL' }}</button>
            </div>

            <div v-if="content.error" class="rounded-[10px] bg-danger-soft px-4 py-3 text-[13px] text-danger-fg wrap-anywhere">
                <span class="font-mono font-semibold">{{ content.error.class }}</span><span v-if="content.error.message">: {{ masked(content.error.message) }}</span>
            </div>

            <dl class="grid grid-cols-5 gap-4 max-[1100px]:grid-cols-3 max-md:grid-cols-2">
                <div v-for="stat in stats" :key="stat.label" class="flex min-w-0 flex-col gap-1.5 p-4" :class="PANEL">
                    <dt :class="CARD_LABEL">{{ stat.label }}</dt>
                    <dd class="truncate font-mono text-lg font-medium tabular-nums" :class="stat.tone" :title="stat.value">{{ stat.value }}</dd>
                </div>
            </dl>

            <section :class="CARD" aria-label="Timing">
                <div class="flex flex-wrap items-baseline justify-between gap-3">
                    <h2 class="text-base font-semibold">Timing</h2>
                    <span class="font-mono text-xs text-muted">{{ formatPrecise(content.duration_ms) }} total</span>
                </div>
                <div class="flex h-3 gap-0.5 overflow-hidden rounded-full bg-line-soft" role="img" aria-label="Time spent per connection phase">
                    <span v-for="segment in segments" :key="segment.key" :class="segment.swatch" :style="{ width: `${segment.share * 100}%` }" />
                </div>
                <div class="flex flex-wrap gap-x-5 gap-y-2">
                    <span v-for="segment in segments" :key="segment.key" :class="LEGEND" class="text-muted">
                        <span :class="[LEGEND_MARK, segment.swatch]" />{{ segment.label }} <span class="text-fg">{{ formatShortDuration(segment.ms) }}</span>
                    </span>
                    <span v-if="content.timing" :class="LEGEND" class="text-faint">DNS not traced separately</span>
                </div>
                <p class="text-[13px] text-fg-2">{{ summary }}</p>
            </section>

            <div class="grid grid-cols-2 gap-5 max-[1100px]:grid-cols-1">
                <section :class="CARD" aria-label="Request">
                    <h2 class="text-base font-semibold">Request</h2>
                    <HeaderRows :headers="content.request_headers" />
                    <BodyBlock
                        :body="content.request_body"
                        :skipped="content.request_body_skipped"
                        :size="content.request_size"
                        :content-type="content.request_content_type"
                    />
                </section>
                <section :class="CARD" aria-label="Response">
                    <h2 class="text-base font-semibold">Response</h2>
                    <HeaderRows :headers="content.response_headers" />
                    <BodyBlock
                        :body="content.response_body"
                        :skipped="content.response_body_skipped"
                        :size="content.response_size"
                        :content-type="content.response_content_type"
                    />
                </section>
            </div>

            <section :class="PANEL" aria-label="Recent calls to this host">
                <h2 class="border-b border-line px-5 py-4 text-base font-semibold">Recent calls to {{ content.host }}</h2>
                <a
                    v-for="item in recent"
                    :key="item.uuid"
                    :href="outgoingCallPath(item.uuid)"
                    class="grid grid-cols-[80px_minmax(0,1fr)_minmax(120px,2fr)_84px] items-center gap-4 border-b border-row-line px-5 py-3 font-mono text-xs text-fg last:border-b-0 hover:bg-surface-muted hover:text-fg max-md:grid-cols-[64px_minmax(0,1fr)_72px]"
                    :class="item.current ? 'bg-row-selected shadow-[inset_3px_0_0_var(--color-accent)]' : ''"
                    :aria-current="item.current ? 'page' : undefined"
                    @click="open($event, outgoingCallPath(item.uuid))"
                >
                    <span class="text-muted">{{ formatTimestamp(item.created_at) }}</span>
                    <span class="truncate text-fg-2" :title="triggerLabel(item.trigger)">{{ triggerLabel(item.trigger) }}</span>
                    <span class="h-2 overflow-hidden rounded-full bg-line-soft max-md:hidden">
                        <span
                            class="block h-full rounded-full"
                            :class="item.status == null || item.status >= 500 ? 'bg-danger' : (item.duration_ms ?? 0) >= call.slow_ms ? 'bg-warn' : 'bg-bar-ok'"
                            :style="{ width: `${((item.duration_ms ?? 0) / longest) * 100}%` }"
                        />
                    </span>
                    <span class="text-right tabular-nums" :class="{ 'text-warn-fg': (item.duration_ms ?? 0) >= call.slow_ms }">{{ formatShortDuration(item.duration_ms) }}</span>
                </a>
            </section>
        </template>
    </section>
</template>
