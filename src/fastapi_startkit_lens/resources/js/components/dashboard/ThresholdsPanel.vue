<script setup lang="ts">
import { createThreshold, errorMessage } from '@lens/api'
import { formatMs } from '@lens/format'
import type { Threshold, ThresholdMetric } from '@lens/types'
import { BUTTON, CARD, EMPTY, SECTION_TITLE } from '@lens/ui'
import { ref } from 'vue'

const props = defineProps<{ thresholds: Threshold[] | null }>()
const emit = defineEmits<{ added: [] }>()

const METRICS: { value: ThresholdMetric; label: string; unit: string }[] = [
    { value: 'query_ms', label: 'Query slower than', unit: 'ms' },
    { value: 'request_p95_ms', label: 'Request P95 over', unit: 'ms' },
    { value: 'error_rate', label: 'Error rate over', unit: '%' },
    { value: 'failed_jobs', label: 'Failed jobs over', unit: 'jobs' },
]
const FIELD = 'h-8 rounded-lg border border-input-line bg-surface px-2 text-[13px] text-fg focus-visible:outline-2 focus-visible:outline-accent'

const adding = ref(false)
const metric = ref<ThresholdMetric>('query_ms')
const value = ref<number | null>(null)
const saving = ref(false)
const error = ref('')

function current(threshold: Threshold): string {
    if (threshold.current == null) return ''
    if (threshold.metric === 'error_rate') return `${threshold.current.toFixed(2)}%`
    if (threshold.metric === 'failed_jobs') return String(threshold.current)
    return formatMs(threshold.current)
}

async function save() {
    if (value.value == null || value.value <= 0) return
    saving.value = true
    error.value = ''
    try {
        await createThreshold(metric.value, value.value)
        adding.value = false
        value.value = null
        emit('added')
    } catch (e) {
        error.value = errorMessage(e)
    } finally {
        saving.value = false
    }
}
</script>

<template>
    <section :class="CARD" class="gap-4" aria-label="Thresholds">
        <div class="flex items-center justify-between gap-3">
            <h2 :class="SECTION_TITLE" class="text-base">Thresholds</h2>
            <button
                type="button"
                class="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg bg-accent px-3 text-[13px] font-medium text-accent-fg hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
                :disabled="props.thresholds === null"
                :title="props.thresholds === null ? 'Threshold storage is not available yet' : undefined"
                @click="adding = !adding"
            >
                + Add threshold
            </button>
        </div>

        <form v-if="adding" class="flex flex-wrap items-center gap-2" @submit.prevent="save">
            <label class="sr-only" for="threshold-metric">Metric</label>
            <select id="threshold-metric" v-model="metric" :class="FIELD">
                <option v-for="option in METRICS" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
            <label class="sr-only" for="threshold-value">Value</label>
            <input id="threshold-value" v-model.number="value" type="number" min="0" step="any" required :class="FIELD" class="w-24" />
            <span class="text-xs text-muted">{{ METRICS.find((option) => option.value === metric)?.unit }}</span>
            <button type="submit" :class="BUTTON" :disabled="saving">Save</button>
            <p v-if="error" class="w-full text-xs text-danger-fg" role="alert">{{ error }}</p>
        </form>

        <ul v-if="thresholds?.length" class="flex flex-col gap-2.5">
            <li
                v-for="threshold in thresholds"
                :key="threshold.id"
                class="flex items-start gap-3 rounded-[10px] border px-4 py-3"
                :class="threshold.breaches ? 'border-warn/40 bg-warn-soft' : 'border-line'"
            >
                <span class="mt-1.5 size-2 shrink-0 rounded-full" :class="threshold.breaches ? 'bg-warn' : 'bg-success'" />
                <span class="flex min-w-0 flex-col gap-0.5">
                    <span class="text-[13px] font-medium">{{ threshold.label }}</span>
                    <span v-if="threshold.breaches" class="font-mono text-xs text-warn-fg">{{ threshold.breaches }} {{ threshold.breaches === 1 ? 'breach' : 'breaches' }}</span>
                    <span v-else class="font-mono text-xs text-muted">within limit{{ current(threshold) ? ` · ${current(threshold)}` : '' }}</span>
                </span>
            </li>
        </ul>
        <p v-else :class="EMPTY">{{ thresholds ? 'No thresholds yet.' : "Thresholds aren't available yet." }}</p>
    </section>
</template>
