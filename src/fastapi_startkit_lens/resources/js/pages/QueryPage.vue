<script setup lang="ts">
import { errorMessage, fetchEntry } from '@lens/api'
import { entryPath, navigate, queriesPath } from '@lens/router'
import { highlightSql, prettySql } from '@lens/sql'
import type { Entry, QueryContent } from '@lens/types'
import { computed, ref, watch } from 'vue'

const props = defineProps<{ uuid: string }>()

const PARENT_TYPES = ['request', 'job']
const TAB = 'cursor-pointer rounded-full border px-3 py-1 text-[13px]'
const TAB_ON = 'border-fg bg-fg text-bg'
const TAB_OFF = 'border-line text-fg'
const RAW = 'mt-1.5 overflow-x-auto rounded-lg border border-line bg-surface p-3 font-mono text-xs/normal break-words whitespace-pre-wrap'
const HEADING = 'mt-4 text-[13px] font-bold tracking-[.04em] text-muted uppercase'

const query = ref<Entry | null>(null)
const state = ref<'loading' | 'ready' | 'missing' | 'failed'>('loading')
const error = ref('')
const showRaw = ref(false)
const copied = ref(false)

const content = computed(() => (query.value?.content ?? {}) as QueryContent)
const formattedSql = computed(() => (query.value ? prettySql(content.value.sql ?? '', content.value.bindings) : ''))
const highlightedSql = computed(() => highlightSql(formattedSql.value))
const rawBindings = computed(() => JSON.stringify(content.value.bindings ?? [], null, 2))
const parent = computed(() => query.value?.batch?.find((item) => PARENT_TYPES.includes(item.type)))

async function load(uuid: string) {
    query.value = null
    showRaw.value = false
    state.value = 'loading'
    try {
        const entry = await fetchEntry(uuid)
        query.value = entry?.type === 'query' ? entry : null
        state.value = query.value ? 'ready' : 'missing'
    } catch (e) {
        error.value = errorMessage(e)
        state.value = 'failed'
    }
}

async function copySql() {
    await navigator.clipboard.writeText(formattedSql.value)
    copied.value = true
    setTimeout(() => (copied.value = false), 1500)
}

watch(() => props.uuid, load, { immediate: true })
</script>

<template>
    <section class="max-w-[1100px]">
        <a :href="queriesPath" class="text-[13px] hover:underline" @click.prevent="navigate(queriesPath)">&larr; Queries</a>

        <p v-if="state === 'loading'" class="py-6 text-muted">Loading query…</p>
        <div v-else-if="state === 'missing'">
            <h2 class="mt-6 mb-3 text-lg font-bold">404 — Query not found</h2>
            <p>No query entry exists with id <code class="font-mono">{{ uuid }}</code>. It may have been pruned.</p>
        </div>
        <p v-else-if="state === 'failed'" class="text-warn-fg">{{ error }}</p>

        <template v-else-if="query">
            <h2 class="mt-4 mb-3 text-lg font-bold">Query</h2>
            <dl class="mb-5 grid grid-cols-[repeat(auto-fit,minmax(180px,1fr))] gap-3 rounded-lg border border-line bg-surface px-4 py-3">
                <div>
                    <dt class="text-[11px] tracking-[.04em] text-muted uppercase">Time</dt>
                    <dd class="mt-0.5 wrap-anywhere">{{ query.created_at }}</dd>
                </div>
                <div>
                    <dt class="text-[11px] tracking-[.04em] text-muted uppercase">Duration</dt>
                    <dd class="mt-0.5 wrap-anywhere">
                        {{ content.duration_ms }} ms
                        <span v-if="content.slow" class="ml-1.5 rounded bg-tag-exception px-1.5 py-px text-[11px] font-semibold text-tag-exception-fg uppercase">slow</span>
                    </dd>
                </div>
                <div>
                    <dt class="text-[11px] tracking-[.04em] text-muted uppercase">Connection</dt>
                    <dd class="mt-0.5 wrap-anywhere">{{ content.connection }}</dd>
                </div>
                <div v-if="parent">
                    <dt class="text-[11px] tracking-[.04em] text-muted uppercase">{{ parent.type === 'job' ? 'Job' : 'Request' }}</dt>
                    <dd class="mt-0.5 wrap-anywhere">
                        <a :href="entryPath(parent)" class="text-[13px] hover:underline" @click.prevent="navigate(entryPath(parent))">{{ parent.summary }}</a>
                    </dd>
                </div>
            </dl>

            <div class="mb-3 flex gap-2">
                <button type="button" :class="[TAB, showRaw ? TAB_OFF : TAB_ON]" @click="showRaw = false">formatted</button>
                <button type="button" :class="[TAB, showRaw ? TAB_ON : TAB_OFF]" @click="showRaw = true">raw + bindings</button>
            </div>

            <div v-if="!showRaw" class="relative rounded-lg bg-code">
                <button
                    type="button"
                    class="absolute top-4 right-4 cursor-pointer rounded p-1 text-code-action hover:text-code-action-hover"
                    :title="copied ? 'Copied' : 'Copy SQL'"
                    :aria-label="copied ? 'Copied' : 'Copy SQL'"
                    @click="copySql"
                >
                    <svg v-if="!copied" viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true">
                        <path d="M9 2a2 2 0 0 0-2 2H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-1a2 2 0 0 0-2-2H9zm0 2h6v2H9V4z" />
                    </svg>
                    <svg v-else viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true">
                        <path d="M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z" />
                    </svg>
                </button>
                <pre class="m-0 py-6 pr-14 pl-6 text-sm/relaxed wrap-anywhere whitespace-pre-wrap"><code class="hljs language-sql" v-html="highlightedSql" /></pre>
            </div>

            <template v-else>
                <h3 :class="HEADING">SQL</h3>
                <pre :class="RAW">{{ content.sql }}</pre>
                <h3 :class="HEADING">Bindings</h3>
                <pre :class="RAW">{{ rawBindings }}</pre>
            </template>
        </template>
    </section>
</template>
