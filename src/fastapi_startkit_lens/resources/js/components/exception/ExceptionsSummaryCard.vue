<script setup lang="ts">
import { formatCount, formatMinute } from '@lens/format'
import type { ExceptionBucket, ExceptionsSummary } from '@lens/types'
import { CARD, CARD_LABEL, HEADLINE, LEGEND, LEGEND_MARK, STAT } from '@lens/ui'
import { computed, ref } from 'vue'

const props = defineProps<{ data: ExceptionsSummary | null; range: string }>()

const TOOLTIP_ROW = 'flex items-center justify-between gap-6'

const hovered = ref<number | null>(null)

const totals = computed(() => props.data?.totals ?? { count: 0, handled: 0, unhandled: 0, users: 0 })
const buckets = computed<ExceptionBucket[]>(() => props.data?.buckets ?? [])
const peak = computed(() => Math.max(1, ...buckets.value.map((bucket) => bucket.handled + bucket.unhandled)))
const active = computed(() => (hovered.value == null ? null : (buckets.value[hovered.value] ?? null)))
const tooltipStyle = computed(() => {
    if (hovered.value == null || !buckets.value.length) return {}
    const center = ((hovered.value + 0.5) / buckets.value.length) * 100
    const shift = center < 20 ? '0%' : center > 80 ? '-100%' : '-50%'
    return { left: `${center}%`, transform: `translateX(${shift})` }
})

const height = (count: number) => `${(count / peak.value) * 100}%`
</script>

<template>
    <section :class="CARD" aria-label="Exception occurrences">
        <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="flex flex-col gap-2">
                <span :class="CARD_LABEL">OCCURRENCES</span>
                <span :class="HEADLINE">{{ formatCount(totals.count) }}</span>
            </div>
            <div class="flex flex-wrap gap-6">
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted"><span :class="LEGEND_MARK" class="bg-bar-ok" />HANDLED</span>
                    <span :class="STAT">{{ formatCount(totals.handled) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-danger-fg"><span :class="LEGEND_MARK" class="bg-danger" />UNHANDLED</span>
                    <span :class="STAT">{{ formatCount(totals.unhandled) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted">USERS AFFECTED</span>
                    <span :class="STAT">{{ formatCount(totals.users) }}</span>
                </div>
            </div>
        </div>
        <div class="relative">
            <div
                class="flex h-[132px] items-end gap-[5px]"
                role="img"
                :aria-label="`${totals.handled} handled and ${totals.unhandled} unhandled exceptions, ${range}`"
                @mouseleave="hovered = null"
            >
                <div
                    v-for="(bucket, index) in buckets"
                    :key="bucket.start"
                    class="flex h-full min-w-0 flex-1 flex-col justify-end"
                    :class="{ 'opacity-70': hovered != null && hovered !== index }"
                    @mouseenter="hovered = index"
                >
                    <span v-if="bucket.unhandled" class="min-h-[3px] rounded-t-[2px] bg-danger" :style="{ height: height(bucket.unhandled) }" />
                    <span
                        v-if="bucket.handled"
                        class="min-h-[3px] bg-bar-ok"
                        :class="{ 'rounded-t-[2px]': !bucket.unhandled }"
                        :style="{ height: height(bucket.handled) }"
                    />
                </div>
            </div>
            <div
                v-if="active"
                class="pointer-events-none absolute top-0 z-10 w-[168px] rounded-[10px] bg-fg px-3 py-2.5 font-mono text-[11px] text-bg shadow-lg"
                :style="tooltipStyle"
                role="status"
            >
                <div class="pb-2">{{ formatMinute(active.start) }}</div>
                <div class="flex flex-col gap-1 border-t border-bg/20 pt-2">
                    <div :class="TOOLTIP_ROW">
                        <span class="flex items-center gap-1.5"><span :class="LEGEND_MARK" class="bg-bar-ok" />HANDLED</span>
                        <span class="tabular-nums">{{ active.handled }}</span>
                    </div>
                    <div :class="TOOLTIP_ROW">
                        <span class="flex items-center gap-1.5"><span :class="LEGEND_MARK" class="bg-danger" />UNHANDLED</span>
                        <span class="tabular-nums">{{ active.unhandled }}</span>
                    </div>
                </div>
                <div :class="TOOLTIP_ROW" class="mt-2 border-t border-bg/20 pt-2">
                    <span>TOTAL</span>
                    <span class="tabular-nums">{{ active.handled + active.unhandled }}</span>
                </div>
            </div>
        </div>
        <div class="flex justify-between font-mono text-[11px] text-muted">
            <span>{{ formatMinute(data?.range.start) }}</span><span>{{ formatMinute(data?.range.end) }}</span>
        </div>
    </section>
</template>
