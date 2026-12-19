<script setup lang="ts">
import {
    errorMessage,
    fetchExceptionGroupPage,
    fetchExceptionOverview,
    fetchExceptionsSummary,
    setExceptionIgnored,
    setExceptionResolved,
} from '@lens/api'
import DetailModal from '@lens/components/DetailModal.vue'
import ExceptionsSummaryCard from '@lens/components/exception/ExceptionsSummaryCard.vue'
import GroupOccurrencesCard from '@lens/components/exception/GroupOccurrencesCard.vue'
import GroupOverviewCard from '@lens/components/exception/GroupOverviewCard.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import Sparkline from '@lens/components/Sparkline.vue'
import { formatCount, formatTimestamp } from '@lens/format'
import type { ExceptionGroup, ExceptionGroupStatus, ExceptionOverview, ExceptionsSummary } from '@lens/types'
import { EMPTY, ERROR_BANNER, type Range, RANGE_LABELS, RANGES } from '@lens/ui'
import { computed, onBeforeUnmount, ref, watch } from 'vue'

const emit = defineEmits<{ changed: [] }>()

const GROUP_LIMIT = 100
const SEARCH_DELAY_MS = 250
const GRID =
    'grid grid-cols-[minmax(0,1fr)_104px_170px_64px_170px] items-center gap-x-4 px-5 max-[1100px]:grid-cols-[minmax(0,1fr)_56px_150px]'
const WIDE_ONLY = 'max-[1100px]:hidden'
const NARROW_ONLY = 'hidden max-[1100px]:flex'
const BADGE = 'inline-flex rounded-full px-2 py-0.5 font-sans text-xs'
const NUM = 'text-right'
const BASE_TABS: { value: ExceptionGroupStatus; label: string }[] = [
    { value: 'all', label: 'View all' },
    { value: 'handled', label: 'Handled' },
    { value: 'unhandled', label: 'Unhandled' },
    { value: 'resolved', label: 'Resolved' },
]

const range = ref<Range>('24H')
const user = ref('')
const search = ref('')
const status = ref<ExceptionGroupStatus>('all')
const summary = ref<ExceptionsSummary | null>(null)
const groups = ref<ExceptionGroup[]>([])
const total = ref(0)
const ignoredCount = ref(0)
const selectedUuid = ref<string | null>(null)
const overview = ref<ExceptionOverview | null>(null)
const pending = ref(0)
const busy = ref(false)
const error = ref('')
let latestSummary = 0
let latestGroups = 0
let latestOverview = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined

const loading = computed(() => pending.value > 0)
const subtitle = computed(() => `Grouped by class and location · ${RANGE_LABELS[range.value].toLowerCase()}`)
const heading = computed(() => `${formatCount(total.value)} exception ${total.value === 1 ? 'group' : 'groups'}`)
const tabs = computed(() => (ignoredCount.value > 0 ? [...BASE_TABS, { value: 'ignored' as const, label: 'Ignored', count: ignoredCount.value }] : BASE_TABS))
const userOptions = computed(() => {
    const options = (summary.value?.users ?? []).map((option) => ({ id: option.id, label: option.name ? `${option.name} (#${option.id})` : `User #${option.id}` }))
    if (user.value && !options.some((option) => option.id === user.value)) options.push({ id: user.value, label: `User #${user.value}` })
    return options
})

async function tracked<T>(work: Promise<T>): Promise<T> {
    pending.value++
    try {
        return await work
    } finally {
        pending.value--
    }
}

async function loadSummary() {
    const ticket = ++latestSummary
    try {
        const payload = await fetchExceptionsSummary(range.value, user.value)
        if (ticket === latestSummary) summary.value = payload
    } catch (e) {
        if (ticket === latestSummary) error.value = errorMessage(e)
    }
}

async function loadGroups() {
    const ticket = ++latestGroups
    try {
        const page = await fetchExceptionGroupPage({ range: range.value, user: user.value, search: search.value, status: status.value, limit: GROUP_LIMIT })
        if (ticket !== latestGroups) return
        groups.value = page.groups
        total.value = page.total
        ignoredCount.value = page.ignored
        if (status.value === 'ignored' && !page.ignored) status.value = 'all'
        const kept = page.groups.find((group) => group.uuid === selectedUuid.value)
        select(kept?.uuid ?? null)
    } catch (e) {
        if (ticket === latestGroups) error.value = errorMessage(e)
    }
}

async function loadOverview(uuid: string | null) {
    const ticket = ++latestOverview
    if (!uuid) {
        overview.value = null
        return
    }
    try {
        const payload = await fetchExceptionOverview(uuid, range.value, user.value)
        if (ticket === latestOverview) overview.value = payload
    } catch (e) {
        if (ticket === latestOverview) error.value = errorMessage(e)
    }
}

function select(uuid: string | null) {
    if (uuid !== selectedUuid.value) overview.value = null
    selectedUuid.value = uuid
    void tracked(loadOverview(uuid))
}

function load() {
    error.value = ''
    return tracked(Promise.all([loadSummary(), loadGroups()]))
}

function reloadGroups() {
    error.value = ''
    return tracked(loadGroups())
}

async function change(work: (familyHash: string, current: ExceptionOverview) => Promise<void>) {
    const current = overview.value
    if (!current?.family_hash || busy.value) return
    busy.value = true
    error.value = ''
    try {
        await work(current.family_hash, current)
        await load()
        emit('changed')
    } catch (e) {
        error.value = errorMessage(e)
    } finally {
        busy.value = false
    }
}

const toggleIgnored = () => change((familyHash, current) => setExceptionIgnored(familyHash, !current.ignored))
const toggleResolved = () => change((familyHash, current) => setExceptionResolved(familyHash, !current.resolved))

function isUnhandled(group: ExceptionGroup): boolean {
    return group.unhandled > 0
}

function typeLabel(group: ExceptionGroup): string {
    return isUnhandled(group) ? 'Unhandled' : 'Handled'
}

function badgeTone(group: ExceptionGroup): string {
    return isUnhandled(group) ? 'bg-danger-soft text-danger-fg' : 'border border-line bg-surface-muted text-muted'
}

onBeforeUnmount(() => clearTimeout(searchTimer))

watch([range, user], load, { immediate: true })
watch(status, reloadGroups)
watch(search, () => {
    clearTimeout(searchTimer)
    searchTimer = setTimeout(reloadGroups, SEARCH_DELAY_MS)
})
</script>

<template>
    <section class="flex flex-col gap-6" :aria-busy="loading">
        <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="flex flex-col gap-1">
                <h1 class="text-[28px] font-semibold tracking-[-0.02em]">Exceptions</h1>
                <p class="text-[13px] text-muted">{{ subtitle }}</p>
            </div>
            <div class="flex flex-wrap items-center gap-3">
                <label
                    class="flex h-9 items-center gap-2 rounded-[10px] border border-input-line bg-surface px-3 text-[13px] text-muted focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent"
                >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <circle cx="12" cy="8" r="4" />
                        <path d="M4 21c0-4 4-6 8-6s8 2 8 6" />
                    </svg>
                    <span class="sr-only">Filter exceptions by user</span>
                    <select v-model="user" class="max-w-[200px] bg-transparent text-fg outline-none">
                        <option value="">All users</option>
                        <option v-for="option in userOptions" :key="option.id" :value="option.id">{{ option.label }}</option>
                    </select>
                </label>
                <SegmentedControl v-model="range" :options="RANGES" label="Time range" variant="solid" />
            </div>
        </div>

        <p v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</p>

        <div class="transition-opacity" :class="{ 'opacity-60': loading }">
            <ExceptionsSummaryCard :data="summary" :range="range" />
        </div>

        <section class="flex flex-col gap-3" aria-label="Exception groups">
            <div class="flex flex-wrap items-center justify-between gap-3">
                <h2 class="text-lg font-semibold">{{ heading }}</h2>
                <div class="flex flex-wrap items-center gap-3 max-md:w-full">
                    <label
                        class="flex h-9 w-[240px] max-w-full items-center gap-2 rounded-[10px] border border-input-line bg-surface px-3 text-muted focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent max-md:w-full"
                    >
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                            <circle cx="11" cy="11" r="7" />
                            <path d="M20 20l-4-4" />
                        </svg>
                        <span class="sr-only">Search exceptions</span>
                        <input
                            v-model="search"
                            type="search"
                            placeholder="Search exceptions"
                            class="min-w-0 grow bg-transparent text-[13px] text-fg outline-none placeholder:text-placeholder"
                        />
                    </label>
                    <SegmentedControl v-model="status" :options="tabs" label="Exception status filter" variant="tabs" />
                </div>
            </div>

            <div
                class="overflow-hidden rounded-[14px] border border-line bg-surface font-mono shadow-[0_1px_2px_var(--color-shadow)] transition-opacity"
                :class="{ 'opacity-60': loading }"
            >
                <div :class="GRID" class="h-11 border-b border-line text-[11px] tracking-[0.06em] text-muted" aria-hidden="true">
                    <span>EXCEPTION</span>
                    <span :class="WIDE_ONLY">TYPE</span>
                    <span><span :class="WIDE_ONLY">OCCURRENCES</span><span :class="NARROW_ONLY">COUNT</span></span>
                    <span :class="[NUM, WIDE_ONLY]">USERS</span>
                    <span :class="NUM">LAST SEEN</span>
                </div>
                <ul>
                    <li v-for="group in groups" :key="group.uuid" class="border-b border-row-line last:border-b-0">
                        <button
                            type="button"
                            :class="[GRID, selectedUuid === group.uuid ? 'border-accent bg-row-selected' : 'border-transparent']"
                            class="w-full cursor-pointer border-l-2 py-3 text-left text-[13px] text-fg hover:bg-surface-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                            :aria-pressed="selectedUuid === group.uuid"
                            @click="select(group.uuid)"
                        >
                            <span class="flex min-w-0 flex-col gap-0.5">
                                <span class="truncate font-semibold" :title="group.class">{{ group.class }}</span>
                                <span v-if="group.message" class="truncate text-xs text-fg-2" :title="group.message">{{ group.message }}</span>
                                <span v-if="group.location" class="truncate text-[11px] text-muted" :title="group.location">{{ group.location }}</span>
                                <span :class="NARROW_ONLY" class="mt-1 items-center gap-2">
                                    <span :class="[BADGE, badgeTone(group)]">{{ typeLabel(group) }}</span>
                                    <span v-if="group.resolved" class="font-sans text-[11px] text-success-fg">Resolved</span>
                                    <span class="font-sans text-[11px] text-muted">{{ formatCount(group.users) }} {{ group.users === 1 ? 'user' : 'users' }}</span>
                                </span>
                            </span>
                            <span :class="WIDE_ONLY">
                                <span :class="[BADGE, badgeTone(group)]">{{ typeLabel(group) }}</span>
                                <span v-if="group.resolved" class="mt-1 block font-sans text-[11px] text-success-fg">Resolved</span>
                            </span>
                            <span class="flex items-center gap-3">
                                <span :class="WIDE_ONLY"><Sparkline :values="group.sparkline" :tone="isUnhandled(group) ? 'danger' : 'neutral'" :label="`${group.count} occurrences over time`" /></span>
                                <span class="tabular-nums">{{ formatCount(group.count) }}</span>
                            </span>
                            <span :class="[NUM, WIDE_ONLY]" class="tabular-nums">{{ formatCount(group.users) }}</span>
                            <span :class="NUM" class="text-xs text-fg-2 tabular-nums">{{ formatTimestamp(group.last_seen) }}</span>
                        </button>
                    </li>
                </ul>
                <div v-if="!groups.length" class="px-5 py-8 text-center font-sans text-[13px] text-muted">No exceptions match this filter.</div>
            </div>
        </section>

        <DetailModal v-if="selectedUuid" close-label="Close exception group" @close="select(null)">
            <template #title>
                <span class="truncate">{{ overview?.class ?? 'Exception group' }}</span>
            </template>
            <p v-if="!overview" :class="EMPTY">Loading exception group…</p>
            <template v-else>
                <GroupOverviewCard :overview="overview" :busy="busy" @ignore="toggleIgnored" @resolve="toggleResolved" />
                <GroupOccurrencesCard :overview="overview" />
            </template>
        </DetailModal>
    </section>
</template>
