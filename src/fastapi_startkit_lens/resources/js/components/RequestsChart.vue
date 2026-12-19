<script setup lang="ts">
import { barSegments, type SegmentKind } from '@lens/charts'
import { formatCount, formatMinute } from '@lens/format'
import type { RequestSeries } from '@lens/types'
import { CARD, CARD_LABEL, HEADLINE, LEGEND, LEGEND_MARK, STAT } from '@lens/ui'
import { computed } from 'vue'

const props = withDefaults(defineProps<{ data: RequestSeries | null; range: string; title?: string; errorLabel?: string }>(), {
    title: 'REQUESTS',
    errorLabel: '5XX',
})

const SEGMENT_CLASSES: Record<SegmentKind, string> = {
    ok: 'bg-bar-ok',
    warn: 'bg-warn',
    err: 'bg-danger',
}

const totals = computed(() => props.data?.totals ?? { count: 0, ok: 0, client_error: 0, server_error: 0 })
const bars = computed(() => barSegments(props.data?.buckets ?? []))
</script>

<template>
    <section :class="CARD" :aria-label="title">
        <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="flex flex-col gap-2">
                <div :class="CARD_LABEL">{{ title }}</div>
                <div :class="HEADLINE">{{ formatCount(totals.count) }}</div>
            </div>
            <div class="flex gap-6">
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted"><span :class="LEGEND_MARK" class="bg-control" />1/2/3XX</span>
                    <span :class="STAT">{{ formatCount(totals.ok) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-warn-fg"><span :class="LEGEND_MARK" class="bg-warn" />4XX</span>
                    <span :class="STAT">{{ formatCount(totals.client_error) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-danger-fg"><span :class="LEGEND_MARK" class="bg-danger" />{{ errorLabel }}</span>
                    <span :class="STAT">{{ formatCount(totals.server_error) }}</span>
                </div>
            </div>
        </div>
        <div class="flex h-[132px] items-end gap-[5px]" role="img" :aria-label="`${title} per interval, ${range}`">
            <div v-for="(segments, index) in bars" :key="index" class="flex h-full min-w-0 flex-1 flex-col justify-end">
                <div
                    v-for="segment in segments"
                    :key="segment.kind"
                    class="min-h-[3px] first:rounded-t-[2px]"
                    :class="SEGMENT_CLASSES[segment.kind]"
                    :style="{ height: segment.height }"
                />
            </div>
        </div>
        <div class="flex justify-between font-mono text-[11px] text-muted">
            <span>{{ formatMinute(data?.range.start) }}</span><span>{{ formatMinute(data?.range.end) }}</span>
        </div>
    </section>
</template>
