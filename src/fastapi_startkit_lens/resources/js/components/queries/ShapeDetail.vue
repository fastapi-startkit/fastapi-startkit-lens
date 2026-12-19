<script setup lang="ts">
import { errorMessage, fetchQueryShape } from '@lens/api'
import DetailModal from '@lens/components/DetailModal.vue'
import { formatCount, formatQueryMs, formatTimestamp, formatTotalTime } from '@lens/format'
import { entryPath, navigate, queryPath } from '@lens/router'
import { highlightSql, prettySql } from '@lens/sql'
import type { QueryShape, QueryShapeDetail } from '@lens/types'
import { CARD_LABEL, EMPTY, SQL_VERB_CLASSES } from '@lens/ui'
import { computed, ref, watch } from 'vue'

const props = defineProps<{
    familyHash: string
    range: string
    summary: QueryShape | null
    connection: string
    slowMs: number | null
}>()
const emit = defineEmits<{ close: [] }>()

const detail = ref<QueryShapeDetail | null>(null)
const state = ref<'loading' | 'ready' | 'missing' | 'failed'>('loading')
const error = ref('')
let latest = 0

async function load() {
    const ticket = ++latest
    state.value = 'loading'
    try {
        const payload = await fetchQueryShape(props.familyHash, props.range)
        if (ticket !== latest) return
        detail.value = payload
        state.value = payload ? 'ready' : 'missing'
    } catch (e) {
        if (ticket !== latest) return
        error.value = errorMessage(e)
        state.value = 'failed'
    }
}

const sql = computed(() => detail.value?.sql ?? props.summary?.sql ?? '')
const verb = computed(() => props.summary?.verb ?? sql.value.trim().split(/\s+/, 1)[0]?.toUpperCase() ?? '')
const highlighted = computed(() => (sql.value ? highlightSql(prettySql(sql.value, null)) : ''))
function isSlow(ms: number | null): boolean {
    return ms != null && props.slowMs != null && ms >= props.slowMs
}

const stats = computed(() => {
    const source = detail.value ?? props.summary
    if (!source) return []
    return [
        { label: 'CALLS', value: formatCount(source.calls), warn: false },
        { label: 'AVG', value: formatQueryMs(source.avg_ms), warn: false },
        { label: 'MAX', value: formatQueryMs(source.max_ms), warn: isSlow(source.max_ms) },
        { label: 'TOTAL TIME', value: formatTotalTime(source.total_ms), warn: false },
    ]
})

watch(() => [props.familyHash, props.range], load, { immediate: true })
</script>

<template>
    <DetailModal close-label="Close query shape" @close="emit('close')">
        <template #title>
            <span :class="SQL_VERB_CLASSES[verb] ?? 'text-fg-2'">{{ verb }}</span>
            <span class="truncate text-muted">· {{ connection }}</span>
        </template>

        <dl v-if="stats.length" class="grid grid-cols-4 gap-4 max-md:grid-cols-2">
            <div v-for="stat in stats" :key="stat.label" class="flex min-w-0 flex-col gap-1">
                <dt :class="CARD_LABEL">{{ stat.label }}</dt>
                <dd class="truncate font-mono text-sm" :class="{ 'text-warn-fg': stat.warn }">{{ stat.value }}</dd>
            </div>
        </dl>

        <pre
            v-if="highlighted"
            class="m-0 rounded-[10px] border border-line bg-surface-muted p-4 text-[13px]/relaxed break-all whitespace-pre-wrap"
        ><code class="hljs hljs-source language-sql" v-html="highlighted" /></pre>

        <div class="flex flex-col gap-2">
            <span :class="CARD_LABEL">RECENT SAMPLES</span>
            <p v-if="state === 'loading'" :class="EMPTY">Loading samples…</p>
            <p v-else-if="state === 'failed'" class="text-[13px] text-danger-fg">{{ error }}</p>
            <p v-else-if="state === 'missing' || !detail?.samples.length" :class="EMPTY">No samples in this range.</p>
            <ul v-else class="flex flex-col divide-y divide-row-line">
                <li
                    v-for="sample in detail.samples"
                    :key="sample.uuid"
                    class="flex items-center gap-3 py-2 text-[13px]"
                >
                    <a
                        :href="queryPath(sample.uuid)"
                        class="shrink-0 font-mono text-xs text-fg-2 hover:underline"
                        @click.prevent="navigate(queryPath(sample.uuid))"
                        >{{ formatTimestamp(sample.created_at) }}</a
                    >
                    <a
                        v-if="sample.parent"
                        :href="entryPath(sample.parent)"
                        class="min-w-0 grow truncate hover:underline"
                        :title="sample.parent.summary ?? undefined"
                        @click.prevent="navigate(entryPath(sample.parent))"
                        >{{ sample.parent.summary || sample.parent.type }}</a
                    >
                    <span v-else class="grow text-muted">—</span>
                    <span class="shrink-0 font-mono text-xs tabular-nums" :class="{ 'text-warn-fg': sample.slow }">{{
                        formatQueryMs(sample.duration_ms)
                    }}</span>
                </li>
            </ul>
        </div>
    </DetailModal>
</template>
