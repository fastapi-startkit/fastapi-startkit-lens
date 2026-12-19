<script setup lang="ts">
import { errorMessage, fetchEntry } from '@lens/api'
import DetailModal from '@lens/components/DetailModal.vue'
import EntryRow from '@lens/components/EntryRow.vue'
import { entryContentJson, entrySql } from '@lens/entryDetail'
import { formatTimestamp } from '@lens/format'
import { entryPath, hasDetailPage, navigate } from '@lens/router'
import { bindingsText } from '@lens/spanDetail'
import { highlightSql, prettySql } from '@lens/sql'
import type { Entry } from '@lens/types'
import { BUTTON, CARD_LABEL, CHIP, EMPTY, ERROR_BANNER } from '@lens/ui'
import { computed, ref, watch } from 'vue'

const props = defineProps<{ uuid: string }>()
const emit = defineEmits<{ close: [] }>()

const BLOCK = 'm-0 rounded-[10px] border border-line bg-surface-muted p-4 font-mono text-[13px]/relaxed whitespace-pre-wrap'

const current = ref(props.uuid)
const entry = ref<Entry | null>(null)
const state = ref<'loading' | 'ready' | 'missing' | 'failed'>('loading')
const error = ref('')
const copied = ref(false)
let latest = 0

const sql = computed(() => (entry.value ? entrySql(entry.value) : null))
const highlighted = computed(() => (sql.value ? highlightSql(prettySql(sql.value, null)) : ''))
const bindings = computed(() => (sql.value ? bindingsText(entry.value?.content.bindings) : null))
const content = computed(() => (entry.value ? entryContentJson(entry.value) : ''))
const fullPage = computed(() => (entry.value && hasDetailPage(entry.value.type) ? entryPath(entry.value) : null))
const related = computed(() => entry.value?.batch?.filter((item) => item.uuid !== entry.value?.uuid) ?? [])

async function load(uuid: string) {
    const ticket = ++latest
    state.value = 'loading'
    error.value = ''
    try {
        const loaded = await fetchEntry(uuid)
        if (ticket !== latest) return
        entry.value = loaded
        state.value = loaded ? 'ready' : 'missing'
    } catch (e) {
        if (ticket !== latest) return
        error.value = errorMessage(e)
        state.value = 'failed'
    }
}

async function copyBody() {
    await navigator.clipboard.writeText(sql.value ?? content.value)
    copied.value = true
    setTimeout(() => (copied.value = false), 1500)
}

function openFullPage(path: string) {
    emit('close')
    navigate(path)
}

watch(() => props.uuid, (uuid) => (current.value = uuid))
watch(current, load, { immediate: true })
</script>

<template>
    <DetailModal close-label="Close entry details" @close="emit('close')">
        <template #title>
            <span v-if="entry" :class="CHIP">{{ entry.type }}</span>
            <span class="truncate">{{ entry?.summary || (state === 'loading' ? 'Loading…' : 'Entry') }}</span>
        </template>
        <template #subtitle>
            <span v-if="entry" class="flex flex-wrap items-center gap-2 text-xs text-muted">
                <span>{{ formatTimestamp(entry.created_at) }}</span>
                <span v-for="tag in entry.tags" :key="tag" class="rounded border border-line px-1.5 text-[11px]">{{ tag }}</span>
            </span>
        </template>

        <p v-if="state === 'loading'" :class="EMPTY">Loading entry…</p>
        <p v-else-if="state === 'missing'" :class="EMPTY">This entry no longer exists. It may have been pruned.</p>
        <p v-else-if="state === 'failed'" :class="ERROR_BANNER" role="alert">{{ error }}</p>
        <template v-else-if="entry">
            <section class="flex flex-col gap-2" aria-label="Entry body">
                <div class="flex items-center justify-between gap-2">
                    <h3 :class="CARD_LABEL">{{ sql ? 'SQL' : 'CONTENT' }}</h3>
                    <button type="button" :class="[BUTTON, 'h-7 px-2.5 text-[12px]']" @click="copyBody">{{ copied ? 'Copied' : sql ? 'Copy SQL' : 'Copy' }}</button>
                </div>
                <pre v-if="highlighted" :class="[BLOCK, 'break-all']"><code class="hljs hljs-source language-sql" v-html="highlighted" /></pre>
                <pre v-else :class="[BLOCK, 'wrap-anywhere text-fg-2']">{{ content }}</pre>
            </section>

            <section v-if="bindings" class="flex flex-col gap-2" aria-label="Bindings">
                <h3 :class="CARD_LABEL">BINDINGS</h3>
                <pre :class="[BLOCK, 'break-all text-fg-2']">{{ bindings }}</pre>
            </section>

            <section v-if="sql" class="flex flex-col gap-2" aria-label="Entry content">
                <h3 :class="CARD_LABEL">CONTENT</h3>
                <pre :class="[BLOCK, 'wrap-anywhere text-fg-2']">{{ content }}</pre>
            </section>

            <section v-if="related.length" class="flex flex-col gap-2" aria-label="Recorded alongside">
                <h3 :class="CARD_LABEL">RECORDED IN THE SAME {{ entry.type === 'job' ? 'JOB' : 'REQUEST' }} ({{ related.length }})</h3>
                <ul class="border-t border-line">
                    <EntryRow v-for="item in related" :key="item.uuid" :entry="item" @open="current = $event.uuid" />
                </ul>
            </section>

            <a v-if="fullPage" :href="fullPage" class="self-start text-[13px] text-link hover:text-link-hover" @click.prevent="openFullPage(fullPage)">Open full page ↗</a>
        </template>
    </DetailModal>
</template>
