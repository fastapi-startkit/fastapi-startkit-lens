<script setup lang="ts">
import { formatCount, formatMinute, formatQueryMs } from '@lens/format'
import type { QueriesDashboard } from '@lens/types'
import { CARD, CARD_LABEL, HEADLINE, LEGEND, LEGEND_MARK, STAT } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ data: QueriesDashboard | null; range: string }>()

const totals = computed(() => props.data?.totals ?? { count: 0, avg_ms: null, max_ms: null, slow: 0 })
const connection = computed(() => (props.data?.connection ?? 'database').toUpperCase())

const bars = computed(() => {
    const buckets = props.data?.buckets ?? []
    const peak = Math.max(0, ...buckets.map((bucket) => bucket.count))
    const height = (value: number) => (peak ? `${(value / peak) * 100}%` : '0')
    return buckets.map((bucket) => ({
        slow: bucket.slow > 0 ? height(bucket.slow) : null,
        fast: bucket.count > bucket.slow ? height(bucket.count - bucket.slow) : null,
    }))
})
</script>

<template>
    <section :class="CARD" aria-label="Queries">
        <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="flex flex-col gap-2">
                <div :class="CARD_LABEL">QUERIES · {{ connection }}</div>
                <div :class="HEADLINE">{{ formatCount(totals.count) }}</div>
            </div>
            <div class="flex gap-8">
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted"><span :class="LEGEND_MARK" class="bg-control" />AVG</span>
                    <span :class="STAT">{{ formatQueryMs(totals.avg_ms) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-warn-fg"
                        ><span :class="LEGEND_MARK" class="bg-warn" />SLOW &gt; {{ data?.slow_ms ?? 100 }}MS</span
                    >
                    <span :class="STAT">{{ formatCount(totals.slow) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted"><span :class="LEGEND_MARK" class="bg-control" />MAX</span>
                    <span :class="STAT">{{ formatQueryMs(totals.max_ms) }}</span>
                </div>
            </div>
        </div>
        <div
            class="flex h-[132px] items-end gap-[5px]"
            role="img"
            :aria-label="`Queries per interval, slow queries highlighted, ${range}`"
        >
            <div v-for="(bar, index) in bars" :key="index" class="flex h-full min-w-0 flex-1 flex-col justify-end">
                <div v-if="bar.slow" class="min-h-[3px] rounded-t-[2px] bg-warn" :style="{ height: bar.slow }" />
                <div
                    v-if="bar.fast"
                    class="min-h-[3px] bg-bar-ok"
                    :class="{ 'rounded-t-[2px]': !bar.slow }"
                    :style="{ height: bar.fast }"
                />
            </div>
        </div>
        <div class="flex justify-between font-mono text-[11px] text-muted">
            <span>{{ formatMinute(data?.range.start) }}</span
            ><span>{{ formatMinute(data?.range.end) }}</span>
        </div>
    </section>
</template>
