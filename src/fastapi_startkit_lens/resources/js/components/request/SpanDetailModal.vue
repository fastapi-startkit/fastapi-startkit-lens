<script setup lang="ts">
import DetailModal from '@lens/components/DetailModal.vue'
import { formatPercent, formatPrecise, SLOW_QUERY_MS } from '@lens/format'
import { navigate } from '@lens/router'
import { bindingsText, spanSource, spanTitle } from '@lens/spanDetail'
import { highlightSql, prettySql } from '@lens/sql'
import type { Span, TimedQuery } from '@lens/types'
import { BUTTON, CARD_LABEL } from '@lens/ui'
import { computed, ref } from 'vue'

const props = withDefaults(defineProps<{ span: Span; query: TimedQuery | null; totalMs: number; scope?: 'request' | 'attempt' }>(), { scope: 'request' })
const emit = defineEmits<{ close: [] }>()

const BLOCK = 'm-0 rounded-[10px] border border-line bg-surface-muted p-4 font-mono text-[13px]/relaxed whitespace-pre-wrap'

const copied = ref(false)

const slow = computed(() => Boolean(props.query?.slow))
const title = computed(() => spanTitle(props.span, props.query))
const sql = computed(() => (props.query?.sql ? prettySql(props.query.sql, null) : ''))
const highlighted = computed(() => (sql.value ? highlightSql(sql.value) : ''))
const bindings = computed(() => bindingsText(props.query?.bindings))
const stats = computed(() => [
    { label: 'DURATION', value: formatPrecise(props.span.duration_ms), warn: slow.value },
    { label: 'STARTED AT', value: props.span.start_ms == null ? '—' : `+${formatPrecise(props.span.start_ms)}`, warn: false },
    { label: `SHARE OF ${props.scope.toUpperCase()}`, value: formatPercent(props.span.duration_ms, props.totalMs), warn: false },
    { label: 'SOURCE', value: spanSource(props.span, props.query), warn: false },
])

async function copyBody() {
    await navigator.clipboard.writeText(sql.value || props.span.label)
    copied.value = true
    setTimeout(() => (copied.value = false), 1500)
}

function openLink(href: string) {
    emit('close')
    navigate(href)
}
</script>

<template>
    <DetailModal close-label="Close span details" @close="emit('close')">
        <template #title>
            <span class="size-3 shrink-0 rounded-full border-2" :class="slow ? 'border-warn' : 'border-faint'" />
            <span class="truncate">{{ title }}</span>
        </template>
        <template #subtitle>
            <span v-if="slow" class="rounded-full bg-warn-soft px-2.5 py-0.5 text-[11px] font-medium text-warn-fg">Over the {{ SLOW_QUERY_MS }}ms slow threshold</span>
        </template>

        <dl class="grid grid-cols-4 gap-4 max-md:grid-cols-2">
            <div v-for="stat in stats" :key="stat.label" class="flex min-w-0 flex-col gap-1">
                <dt :class="CARD_LABEL">{{ stat.label }}</dt>
                <dd class="font-mono text-sm wrap-anywhere" :class="{ 'text-warn-fg': stat.warn }">{{ stat.value }}</dd>
            </div>
        </dl>

        <section class="flex flex-col gap-2" aria-label="Span body">
            <div class="flex items-center justify-between gap-2">
                <h3 :class="CARD_LABEL">{{ sql ? 'SQL' : 'DETAILS' }}</h3>
                <button type="button" :class="[BUTTON, 'h-7 px-2.5 text-[12px]']" @click="copyBody">{{ copied ? 'Copied' : sql ? 'Copy SQL' : 'Copy' }}</button>
            </div>
            <pre v-if="highlighted" :class="[BLOCK, 'break-all']"><code class="hljs hljs-source language-sql" v-html="highlighted" /></pre>
            <pre v-else :class="[BLOCK, 'wrap-anywhere text-fg-2']">{{ span.label }}</pre>
        </section>

        <section v-if="bindings" class="flex flex-col gap-2" aria-label="Bindings">
            <h3 :class="CARD_LABEL">BINDINGS</h3>
            <pre :class="[BLOCK, 'break-all text-fg-2']">{{ bindings }}</pre>
        </section>

        <a v-if="span.href" :href="span.href" class="self-start text-[13px] text-link hover:text-link-hover" @click.prevent="openLink(span.href)">View call ↗</a>
    </DetailModal>
</template>
