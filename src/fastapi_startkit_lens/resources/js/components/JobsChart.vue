<script setup lang="ts">
import { barSegments, type SegmentKind } from '@lens/charts'
import { formatCount, formatMinute } from '@lens/format'
import type { JobsDashboard } from '@lens/types'
import { CARD, CARD_LABEL, HEADLINE, LEGEND, LEGEND_MARK, STAT } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ data: JobsDashboard | null; range: string }>()

const SEGMENT_CLASSES: Record<SegmentKind, string> = {
    ok: 'bg-bar-ok',
    warn: 'bg-warn',
    err: 'bg-danger',
}

const totals = computed(() => props.data?.totals ?? { processed: 0, failed: 0 })
const bars = computed(() =>
    barSegments(
        (props.data?.buckets ?? []).map((bucket) => ({
            start: bucket.start,
            avg_ms: bucket.avg_ms,
            ok: bucket.processed,
            client_error: 0,
            server_error: bucket.failed,
        })),
    ),
)
</script>

<template>
    <section :class="CARD" aria-label="Jobs">
        <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="flex flex-col gap-2">
                <div :class="CARD_LABEL">JOBS</div>
                <div :class="HEADLINE">{{ formatCount(totals.processed + totals.failed) }}</div>
            </div>
            <div class="flex gap-6">
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted"><span :class="LEGEND_MARK" class="bg-control" />PROCESSED</span>
                    <span :class="STAT">{{ formatCount(totals.processed) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-danger-fg"><span :class="LEGEND_MARK" class="bg-danger" />FAILED</span>
                    <span :class="STAT">{{ formatCount(totals.failed) }}</span>
                </div>
            </div>
        </div>
        <div class="flex h-[132px] items-end gap-[5px]" role="img" :aria-label="`Jobs per interval, ${range}`">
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
