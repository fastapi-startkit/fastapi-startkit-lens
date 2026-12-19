<script setup lang="ts">
import { formatCount, formatPrecise, formatTimestamp } from '@lens/format'
import { exceptionPath, jobPath, navigate, requestPath } from '@lens/router'
import type { ExceptionOverview } from '@lens/types'
import { CARD_LABEL, PANEL } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ overview: ExceptionOverview }>()

const latest = computed(() => props.overview.latest)
const latestPath = computed(() => {
    const target = latest.value.target_uuid
    if (target && latest.value.kind === 'job') return jobPath(target)
    if (target && latest.value.kind === 'request') return requestPath(target)
    return exceptionPath(latest.value.uuid)
})
const latestSummary = computed(() => {
    const { kind, status, duration_ms: duration } = latest.value
    if (!kind) return `exception · ${formatTimestamp(latest.value.created_at)}`
    const after = duration == null ? '' : ` after ${formatPrecise(duration)}`
    return `${kind} · ${status ?? 'recorded'}${after}`
})
const facts = computed(() => [
    { label: 'FIRST SEEN', value: formatTimestamp(props.overview.first_seen) },
    { label: 'LAST SEEN', value: formatTimestamp(props.overview.last_seen) },
    { label: 'TOTAL', value: formatCount(props.overview.total) },
    { label: 'USERS', value: formatCount(props.overview.users) },
])
</script>

<template>
    <section :class="PANEL" class="flex flex-col gap-5 p-5" aria-label="Occurrences">
        <h2 class="text-sm font-semibold">Occurrences</h2>
        <dl class="grid grid-cols-2 gap-x-4 gap-y-4">
            <div v-for="fact in facts" :key="fact.label" class="flex min-w-0 flex-col gap-1">
                <dt :class="CARD_LABEL">{{ fact.label }}</dt>
                <dd class="truncate font-mono text-[13px] tabular-nums">{{ fact.value }}</dd>
            </div>
        </dl>
        <a
            :href="latestPath"
            class="flex items-center justify-between gap-3 rounded-[10px] border border-line px-4 py-3 text-fg hover:bg-surface-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
            @click.prevent="navigate(latestPath)"
        >
            <span class="flex min-w-0 flex-col gap-0.5">
                <span class="text-[13px] font-medium">Latest occurrence</span>
                <span class="truncate font-mono text-[11px] text-muted">{{ latestSummary }}</span>
            </span>
            <svg class="shrink-0 text-muted" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7M8 7h9v9" /></svg>
        </a>
    </section>
</template>
