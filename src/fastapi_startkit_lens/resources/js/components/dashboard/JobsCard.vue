<script setup lang="ts">
import { formatCount } from '@lens/format'
import type { JobsDashboard } from '@lens/types'
import { CARD, CARD_LABEL, EMPTY, HEADLINE, LEGEND, STAT } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ jobs: JobsDashboard | null }>()

const bars = computed(() => {
    const buckets = props.jobs?.buckets ?? []
    const peak = Math.max(0, ...buckets.map((bucket) => bucket.processed + bucket.failed))
    const height = (value: number) => (peak ? `${(value / peak) * 100}%` : '0')
    return buckets.map((bucket) => ({ failed: height(bucket.failed), processed: height(bucket.processed), start: bucket.start }))
})
const total = computed(() => (props.jobs ? props.jobs.totals.processed + props.jobs.totals.failed : 0))
</script>

<template>
    <section :class="CARD" class="gap-3" aria-label="Jobs">
        <div class="flex items-start justify-between gap-3">
            <div class="flex flex-col gap-2">
                <span :class="CARD_LABEL">JOBS</span>
                <span :class="HEADLINE">{{ jobs ? formatCount(total) : '—' }}</span>
            </div>
            <div v-if="jobs" class="flex gap-5">
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-muted">PROCESSED</span>
                    <span :class="STAT" class="text-lg">{{ formatCount(jobs.totals.processed) }}</span>
                </div>
                <div class="flex flex-col items-end gap-2">
                    <span :class="LEGEND" class="text-danger-fg">FAILED</span>
                    <span :class="STAT" class="text-lg">{{ formatCount(jobs.totals.failed) }}</span>
                </div>
            </div>
        </div>
        <template v-if="jobs">
            <div class="flex h-12 items-end gap-[3px]" role="img" aria-label="Jobs processed and failed per interval">
                <div v-for="bar in bars" :key="bar.start" class="flex h-full min-w-0 flex-1 flex-col justify-end">
                    <div v-if="bar.failed !== '0'" class="min-h-[2px] rounded-t-[2px] bg-danger" :style="{ height: bar.failed }" />
                    <div v-if="bar.processed !== '0'" class="min-h-[2px] bg-bar-ok first:rounded-t-[2px]" :style="{ height: bar.processed }" />
                </div>
            </div>
            <div class="flex items-center justify-between gap-3 border-t border-line-soft pt-3 text-[13px]">
                <span class="text-muted">Most failing</span>
                <span v-if="jobs.most_failing" class="truncate font-mono text-danger-fg">{{ jobs.most_failing.name }} · {{ jobs.most_failing.count }}</span>
                <span v-else class="text-faint">none</span>
            </div>
        </template>
        <p v-else :class="EMPTY">Job statistics aren't aggregated yet.</p>
    </section>
</template>
