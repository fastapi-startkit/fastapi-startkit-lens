<script setup lang="ts">
import { errorMessage, fetchEntry, setExceptionResolved } from '@lens/api'
import FactsCard from '@lens/components/exception/FactsCard.vue'
import OccurrencesChart from '@lens/components/exception/OccurrencesChart.vue'
import OccurrencesTable from '@lens/components/exception/OccurrencesTable.vue'
import StackTrace from '@lens/components/exception/StackTrace.vue'
import UserCard from '@lens/components/exception/UserCard.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import { loadExceptionGroup, requestLabel } from '@lens/exceptionGroup'
import { exceptionMarkdown, groupFrames, parseTraceback } from '@lens/exceptions'
import { formatTimestamp } from '@lens/format'
import { exceptionsPath, navigate, requestPath } from '@lens/router'
import type { Entry, ExceptionContent, ExceptionGroupDetail } from '@lens/types'
import { BUTTON, CHIP, ERROR_BANNER, PANEL, PRIMARY_BUTTON, type Range, RANGES } from '@lens/ui'
import { computed, ref, watch } from 'vue'

const props = defineProps<{ uuid: string }>()

const COPIED_MS = 1500

const entry = ref<Entry | null>(null)
const group = ref<ExceptionGroupDetail | null>(null)
const state = ref<'loading' | 'ready' | 'missing' | 'failed'>('loading')
const error = ref('')
const range = ref<Range>('24H')
const user = ref<string | null>(null)
const copied = ref(false)
const resolving = ref(false)
let latest = 0
let latestGroup = 0

const content = computed(() => (entry.value?.content ?? {}) as ExceptionContent)
const frames = computed(() => content.value.frames ?? parseTraceback(content.value.traceback ?? ''))
const frameGroups = computed(() => groupFrames(frames.value))
const showsTruncatedNote = computed(() => Boolean(content.value.traceback_truncated) && !content.value.frames?.length)
const request = computed(() => entry.value?.batch?.find((item) => item.type === 'request') ?? null)
const requestText = computed(() => requestLabel(content.value))
const requestStatus = computed(() => request.value?.summary.split(' -> ')[1] ?? null)
const handled = computed(() => Boolean(content.value.handled))
const versions = computed(() =>
    [content.value.python_version && `PYTHON ${content.value.python_version}`, content.value.startkit_version && `STARTKIT ${content.value.startkit_version}`].filter(
        (value): value is string => Boolean(value),
    ),
)
const userOptions = computed(() => {
    const ids = new Set<string>()
    if (content.value.user_id != null) ids.add(String(content.value.user_id))
    for (const occurrence of group.value?.occurrences ?? []) if (occurrence.user) ids.add(String(occurrence.user.id))
    if (user.value) ids.add(user.value)
    return [...ids]
})

async function loadEntry(uuid: string) {
    const ticket = ++latest
    state.value = 'loading'
    entry.value = null
    group.value = null
    latestGroup++
    try {
        const loaded = await fetchEntry(uuid)
        if (ticket !== latest) return
        if (loaded?.type !== 'exception') {
            state.value = 'missing'
            return
        }
        entry.value = loaded
        state.value = 'ready'
        await loadGroup()
    } catch (e) {
        if (ticket !== latest) return
        error.value = errorMessage(e)
        state.value = entry.value ? 'ready' : 'failed'
    }
}

async function loadGroup() {
    if (!entry.value) return
    const ticket = ++latestGroup
    error.value = ''
    try {
        const loaded = await loadExceptionGroup(entry.value, range.value, user.value)
        if (ticket === latestGroup) group.value = loaded
    } catch (e) {
        if (ticket === latestGroup) error.value = errorMessage(e)
    }
}

async function copyMarkdown() {
    await navigator.clipboard.writeText(exceptionMarkdown(content.value, frames.value, requestText.value))
    copied.value = true
    setTimeout(() => (copied.value = false), COPIED_MS)
}

async function toggleResolved() {
    const current = group.value
    if (!current?.family_hash) return
    resolving.value = true
    try {
        const resolve = !current.resolved_at
        await setExceptionResolved(current.family_hash, resolve)
        group.value = { ...current, resolved_at: resolve ? new Date().toISOString() : null }
    } catch (e) {
        error.value = errorMessage(e)
    } finally {
        resolving.value = false
    }
}

watch(() => props.uuid, loadEntry, { immediate: true })
watch([range, user], loadGroup)
</script>

<template>
    <section class="flex flex-col gap-5" :aria-busy="state === 'loading'">
        <nav class="flex items-center gap-2 text-[13px] text-muted" aria-label="Breadcrumb">
            <a :href="exceptionsPath" class="hover:text-fg" @click.prevent="navigate(exceptionsPath)">Exceptions</a>
            <span aria-hidden="true">/</span>
            <span class="truncate font-mono text-fg-2">{{ content.class ?? uuid }}</span>
        </nav>

        <p v-if="state === 'loading'" class="py-6 text-muted">Loading exception…</p>
        <div v-else-if="state === 'missing'" class="flex flex-col gap-2 py-6">
            <h1 class="text-lg font-semibold">Exception not found</h1>
            <p class="text-muted">No exception entry exists with id <code class="font-mono">{{ uuid }}</code>. It may have been pruned.</p>
        </div>
        <p v-else-if="state === 'failed'" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <template v-else>
            <h1 class="text-2xl font-semibold tracking-[-0.01em] wrap-anywhere">{{ content.message || content.class }}</h1>

            <div class="flex flex-wrap items-center justify-between gap-3">
                <div v-if="requestText" class="flex min-w-0 items-center gap-2 rounded-lg border border-line bg-surface px-3 py-1.5 font-mono text-xs">
                    <span :class="CHIP">request</span>
                    <span class="truncate">{{ requestText }}</span>
                    <span v-if="requestStatus" class="rounded bg-danger-soft px-1.5 text-danger-fg">{{ requestStatus }}</span>
                    <span class="text-muted">{{ formatTimestamp(entry?.created_at) }}</span>
                    <a v-if="request" :href="requestPath(request.uuid)" class="text-accent" @click.prevent="navigate(requestPath(request.uuid))">View request ↗</a>
                </div>
                <span v-else />
                <div class="flex flex-wrap items-center gap-3">
                    <label class="relative">
                        <span class="sr-only">Filter by user</span>
                        <select v-model="user" :class="BUTTON" class="appearance-none pr-8">
                            <option :value="null">All users</option>
                            <option v-for="id in userOptions" :key="id" :value="id">user:{{ id }}</option>
                        </select>
                        <svg class="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 text-muted" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
                    </label>
                    <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
                </div>
            </div>

            <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

            <div v-if="group" class="grid grid-cols-2 gap-5 max-[1100px]:grid-cols-1">
                <FactsCard :group="group" />
                <OccurrencesChart :buckets="group.buckets" />
            </div>
            <p v-else class="py-2 text-muted">Loading occurrences…</p>

            <section :class="PANEL" aria-label="Exception">
                <div class="flex flex-wrap items-start justify-between gap-4 border-b border-line p-5">
                    <div class="flex min-w-0 flex-col gap-2">
                        <span class="w-fit rounded px-1.5 py-px font-mono text-[11px] font-semibold" :class="handled ? 'bg-surface-muted text-fg-2' : 'bg-danger text-accent-fg'">
                            {{ handled ? 'HANDLED' : 'UNHANDLED' }}
                        </span>
                        <h2 class="font-mono text-xl font-semibold wrap-anywhere">{{ content.class }}</h2>
                        <p class="text-[13px] text-fg-2 wrap-anywhere">{{ content.message }}</p>
                    </div>
                    <div class="flex flex-wrap items-center gap-2">
                        <button type="button" :class="BUTTON" @click="copyMarkdown">{{ copied ? 'Copied' : 'Copy as Markdown' }}</button>
                        <span v-if="versions.length" class="flex h-8 items-center gap-3 rounded-lg border border-line px-3 font-mono text-[11px] text-muted">
                            <span v-for="version in versions" :key="version">{{ version }}</span>
                        </span>
                        <button
                            type="button"
                            :class="PRIMARY_BUTTON"
                            :disabled="!group?.family_hash || resolving"
                            :title="group?.family_hash ? undefined : 'Resolving needs exception fingerprints, which aren\'t recorded yet'"
                            @click="toggleResolved"
                        >
                            {{ group?.resolved_at ? 'Reopen' : 'Mark resolved' }}
                        </button>
                    </div>
                </div>
                <p v-if="showsTruncatedNote"class="border-b border-line bg-warn-soft px-5 py-2.5 text-xs text-warn-fg">
                    The recorded traceback was truncated, so the innermost frames may be missing.
                </p>
                <StackTrace v-if="frames.length" :key="uuid" :groups="frameGroups" :entrypoint="content.entrypoint ?? null" />
                <pre v-else class="m-0 overflow-x-auto p-5 font-mono text-xs/relaxed whitespace-pre-wrap">{{ content.traceback }}</pre>
            </section>

            <UserCard v-if="group?.user" :user="group.user" />
            <OccurrencesTable v-if="group" :occurrences="group.occurrences" />
        </template>
    </section>
</template>
