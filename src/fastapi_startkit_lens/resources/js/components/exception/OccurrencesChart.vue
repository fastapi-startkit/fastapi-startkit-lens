<script setup lang="ts">
import { formatMinute } from '@lens/format'
import type { ExceptionGroupDetail } from '@lens/types'
import { CARD_LABEL, HEADLINE, LEGEND, LEGEND_MARK, PANEL } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ buckets: ExceptionGroupDetail['buckets'] }>()

const handled = computed(() => props.buckets.reduce((total, bucket) => total + bucket.handled, 0))
const unhandled = computed(() => props.buckets.reduce((total, bucket) => total + bucket.unhandled, 0))
const peak = computed(() => Math.max(1, ...props.buckets.map((bucket) => bucket.handled + bucket.unhandled)))
const height = (count: number) => `${(count / peak.value) * 100}%`
const now = new Date().toISOString()
</script>

<template>
    <section :class="PANEL" class="flex flex-col gap-4 p-5" aria-label="Occurrences">
        <div class="flex items-start justify-between gap-4">
            <div class="flex flex-col gap-2">
                <span :class="CARD_LABEL">OCCURRENCES</span>
                <span :class="HEADLINE">{{ handled + unhandled }}</span>
            </div>
            <div class="flex gap-8">
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted"><span :class="LEGEND_MARK" class="bg-faint" />HANDLED</span>
                    <span class="text-xl tabular-nums">{{ handled }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-danger-fg"><span :class="LEGEND_MARK" class="bg-danger" />UNHANDLED</span>
                    <span class="text-xl tabular-nums">{{ unhandled }}</span>
                </div>
            </div>
        </div>
        <div class="flex h-[120px] items-end gap-1 border-b border-line" role="img" :aria-label="`${handled} handled and ${unhandled} unhandled occurrences`">
            <div v-for="bucket in buckets" :key="bucket.start" class="flex h-full grow flex-col justify-end">
                <span class="rounded-t-[2px] bg-danger" :style="{ height: height(bucket.unhandled) }" />
                <span class="bg-faint" :style="{ height: height(bucket.handled) }" />
            </div>
        </div>
        <div class="flex justify-between font-mono text-[11px] text-muted">
            <span>{{ formatMinute(buckets[0]?.start) }}</span>
            <span>{{ formatMinute(now) }}</span>
        </div>
    </section>
</template>
