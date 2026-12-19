<script setup lang="ts">
import { CHART_HEIGHT, CHART_WIDTH, durationLines } from '@lens/charts'
import { formatMs, formatShortDuration, formatMinute } from '@lens/format'
import type { RequestSeries } from '@lens/types'
import { CARD, CARD_LABEL, HEADLINE, LEGEND, LEGEND_MARK, STAT } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{
    data: RequestSeries | null
    range: string
    showMax?: boolean
    threshold?: number | null
    subject?: string
}>()

const duration = computed(() => props.data?.duration ?? { min: null, max: null, avg: null, p95: null })
const lines = computed(() => durationLines(props.data?.buckets ?? []))
const durationRange = computed(() => {
    const { min, max } = duration.value
    if (min == null) return '—'
    return min === max ? formatShortDuration(min) : `${formatShortDuration(min)} — ${formatShortDuration(max)}`
})
</script>

<template>
    <section :class="CARD" aria-label="Duration">
        <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="flex flex-col gap-2">
                <div :class="CARD_LABEL">DURATION</div>
                <div :class="HEADLINE">{{ durationRange }}</div>
            </div>
            <div class="flex gap-6">
                <div v-if="threshold !== undefined" class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-accent"
                        ><span :class="LEGEND_MARK" class="bg-accent" />THRESHOLD</span
                    >
                    <span :class="STAT">{{ threshold == null ? 'N/A' : formatMs(threshold) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted"><span :class="LEGEND_MARK" class="bg-line-avg" />AVG</span>
                    <span :class="STAT">{{ formatMs(duration.avg) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-warn-fg"><span :class="LEGEND_MARK" class="bg-warn" />P95</span>
                    <span :class="STAT">{{ formatMs(duration.p95) }}</span>
                </div>
                <div v-if="showMax" class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted"><span :class="LEGEND_MARK" class="bg-faint" />MAX</span>
                    <span :class="STAT">{{ formatMs(duration.max) }}</span>
                </div>
            </div>
        </div>
        <div class="h-[132px] border-b border-line-soft">
            <svg
                class="block h-[132px] w-full"
                :viewBox="`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`"
                preserveAspectRatio="none"
                role="img"
                :aria-label="`Average and P95 ${subject ?? 'request'} duration, ${range}`"
            >
                <path
                    class="fill-none stroke-line-avg stroke-[1.5]"
                    stroke-linejoin="round"
                    stroke-linecap="round"
                    :d="lines.avg_ms"
                    vector-effect="non-scaling-stroke"
                />
                <path
                    class="fill-none stroke-warn stroke-[1.75]"
                    stroke-linejoin="round"
                    stroke-linecap="round"
                    :d="lines.p95_ms"
                    vector-effect="non-scaling-stroke"
                />
            </svg>
        </div>
        <div class="flex justify-between font-mono text-[11px] text-muted">
            <span>{{ formatMinute(data?.range.start) }}</span
            ><span>{{ formatMinute(data?.range.end) }}</span>
        </div>
    </section>
</template>
