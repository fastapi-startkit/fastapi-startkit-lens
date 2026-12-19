<script setup lang="ts">
import { deleteAllEntries, errorMessage, fetchSettings, saveSettings } from '@lens/api'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import { config } from '@lens/config'
import { applyTimeDisplay, formatCount } from '@lens/format'
import { useModalDialog } from '@lens/modal'
import {
    canConfirmDelete,
    FREQUENCY_OPTIONS,
    formatBytes,
    nextPruneRun,
    pruneCommand,
    pruneCron,
    RETENTION_OPTIONS,
    type PruneDraft,
    type PruneFrequency,
} from '@lens/pruneSettings'
import {
    type Clock,
    CLOCK_OPTIONS,
    DEFAULT_DISPLAY,
    minuteIn,
    recordedIn,
    runIn,
    type TimeDisplay,
    timezoneOptions,
    UTC_DISPLAY,
    zoneLabel,
} from '@lens/timeDisplay'
import type { LensSettings } from '@lens/types'
import { BUTTON, CARD_LABEL, ERROR_BANNER, SETTINGS_ICON } from '@lens/ui'
import { computed, onMounted, ref, useTemplateRef } from 'vue'

const emit = defineEmits<{ close: [] }>()

const ROW = 'flex items-center gap-4 max-md:flex-col max-md:items-stretch max-md:gap-2'
const ROW_LABEL = 'w-[120px] shrink-0 text-[13px] text-fg max-md:w-auto'
const CARD = 'rounded-xl border border-line bg-surface'
const SECTION_LABEL = 'flex items-center gap-2 px-1 text-[11px] text-muted'
const SECTION_NAME = 'font-mono tracking-[0.08em]'
const STAT_VALUE = 'text-[17px] font-medium tabular-nums'

const CLOCK_ICON = 'M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z'
const DATABASE_ICON = 'M4 6c0 1.66 3.58 3 8 3s8-1.34 8-3-3.58-3-8-3-8 1.34-8 3Zm0 0v12c0 1.66 3.58 3 8 3s8-1.34 8-3V6M4 12c0 1.66 3.58 3 8 3s8-1.34 8-3'
const WARNING_ICON = 'M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z'

const opened = new Date()
const dialog = useTemplateRef<HTMLDialogElement>('dialog')
const backdrop = useModalDialog(dialog, () => emit('close'))
const settings = ref<LensSettings | null>(null)
const draft = ref<PruneDraft & TimeDisplay>({
    enabled: true,
    hours: 24,
    frequency: 'hourly',
    keep_exceptions: false,
    ...DEFAULT_DISPLAY,
})
const typed = ref('')
const saving = ref(false)
const deleting = ref(false)
const error = ref('')

const subtitle = ['Lens storage for', [config.app_name, config.environment].filter(Boolean).join(' · ')].join(' ')

const supportedZones = Intl.supportedValuesOf('timeZone')

const hours = computed({
    get: () => String(draft.value.hours),
    set: (value: string) => (draft.value.hours = Number(value)),
})
const frequency = computed({
    get: () => draft.value.frequency,
    set: (value: PruneFrequency) => (draft.value.frequency = value),
})
const clock = computed({
    get: () => draft.value.clock,
    set: (value: Clock) => (draft.value.clock = value),
})

const display = computed<TimeDisplay>(() => ({ timezone: draft.value.timezone, clock: draft.value.clock }))
const utcDisplay = computed<TimeDisplay>(() => ({ timezone: 'UTC', clock: draft.value.clock }))

const zones = computed(() => {
    const options = timezoneOptions(opened, supportedZones)
    const stored = draft.value.timezone
    if (options.some((option) => option.value === stored)) return options
    return [{ value: stored, label: zoneLabel(stored, opened) }, ...options]
})

const preview = computed(() => ({
    recorded: recordedIn(opened, UTC_DISPLAY).replace(/ UTC$/, ''),
    shown: recordedIn(opened, display.value),
}))

const command = computed(() => pruneCommand(draft.value))
const cron = computed(() => pruneCron(draft.value.frequency))

function bothZones(date: Date) {
    return { local: runIn(date, display.value), utc: runIn(date, utcDisplay.value).replace(/ UTC$/, '') }
}

const nextRun = computed(() => {
    const next = nextPruneRun(draft.value, opened)
    return next ? bothZones(next) : null
})

const lastRun = computed(() => {
    const schedule = settings.value?.schedule
    return schedule?.last_run_at ? { ...bothZones(new Date(schedule.last_run_at)), removed: schedule.last_removed ?? 0 } : null
})

const oldest = computed(() => {
    const oldestAt = settings.value?.stats.oldest_at
    return oldestAt ? minuteIn(new Date(oldestAt), display.value) : '—'
})

const entries = computed(() => settings.value?.stats.entries ?? 0)
const canDelete = computed(() => settings.value?.can_delete === true)
const deleteReady = computed(() => canDelete.value && canConfirmDelete(typed.value) && entries.value > 0 && !deleting.value)

function adopt(loaded: LensSettings) {
    settings.value = loaded
    const { enabled, hours, frequency, keep_exceptions } = loaded.schedule
    draft.value = { enabled, hours, frequency, keep_exceptions, ...loaded.display }
}

async function load() {
    try {
        adopt(await fetchSettings())
    } catch (failure) {
        error.value = errorMessage(failure)
    }
}

async function save() {
    saving.value = true
    error.value = ''
    try {
        const saved = await saveSettings(draft.value)
        applyTimeDisplay(saved.display)
        emit('close')
    } catch (failure) {
        error.value = errorMessage(failure)
    } finally {
        saving.value = false
    }
}

async function deleteEverything() {
    if (!deleteReady.value) return
    deleting.value = true
    error.value = ''
    try {
        await deleteAllEntries(typed.value.trim())
        typed.value = ''
        const unsaved = { ...draft.value }
        await load()
        draft.value = unsaved
    } catch (failure) {
        error.value = errorMessage(failure)
    } finally {
        deleting.value = false
    }
}

onMounted(load)
</script>

<template>
    <dialog
        ref="dialog"
        class="m-auto flex w-[560px] max-h-[calc(100dvh-32px)] max-w-[calc(100vw-32px)] flex-col overflow-hidden rounded-[16px] border border-line bg-surface p-0 text-fg shadow-[0_24px_64px_rgba(0,0,0,0.18)] backdrop:bg-black/40"
        aria-labelledby="lens-settings-title"
        @cancel.prevent="emit('close')"
        @pointerdown="backdrop.pointerdown"
        @click="backdrop.click"
    >
        <header class="flex shrink-0 items-center gap-3 border-b border-line px-5 py-4">
            <span class="flex size-9 shrink-0 items-center justify-center rounded-[9px] border border-line bg-surface-muted text-fg-2">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path :d="SETTINGS_ICON" />
                </svg>
            </span>
            <div class="flex min-w-0 grow flex-col">
                <h2 id="lens-settings-title" class="text-[15px] font-semibold">Settings</h2>
                <p class="truncate text-[12px] text-muted">{{ subtitle }}</p>
            </div>
            <button type="button" :class="[BUTTON, 'size-8 justify-center px-0']" aria-label="Close settings" @click="emit('close')">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
                    <path d="M6 6l12 12M18 6 6 18" />
                </svg>
            </button>
        </header>

        <div class="flex min-h-0 grow flex-col gap-3 overflow-y-auto overscroll-contain bg-surface-muted px-5 py-4">
            <div v-if="error" :class="ERROR_BANNER" role="alert">{{ error }}</div>

            <section class="flex flex-col gap-2" aria-labelledby="lens-general-title">
                <h3 id="lens-general-title" :class="SECTION_LABEL">
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path :d="CLOCK_ICON" />
                    </svg>
                    <span :class="SECTION_NAME">GENERAL</span><span>· how times are shown</span>
                </h3>
                <div :class="[CARD, 'flex flex-col gap-3.5 p-4']">
                    <div>
                        <h4 class="text-[13px] font-semibold">Time display</h4>
                        <p class="text-[12px] text-fg-2">Every timestamp on every page is shown in this timezone and format.</p>
                    </div>
                    <div :class="ROW">
                        <label for="lens-timezone" :class="ROW_LABEL">Timezone</label>
                        <select
                            id="lens-timezone"
                            v-model="draft.timezone"
                            class="h-9 min-w-0 grow cursor-pointer rounded-lg border border-line bg-surface px-3 font-mono text-[12px] focus:outline-2 focus:outline-offset-1 focus:outline-accent"
                        >
                            <option v-for="zone in zones" :key="zone.value" :value="zone.value">{{ zone.label }}</option>
                        </select>
                    </div>
                    <div :class="ROW">
                        <span :class="ROW_LABEL">Clock</span>
                        <SegmentedControl v-model="clock" class="grow" :options="CLOCK_OPTIONS" label="Clock" variant="tabs" />
                    </div>
                    <div class="flex items-center gap-4 rounded-lg border border-line bg-surface-muted px-3 py-2.5 max-md:flex-col max-md:items-start max-md:gap-1">
                        <span class="grow text-[11px] text-muted">Preview · recorded {{ preview.recorded }} UTC</span>
                        <span class="font-mono text-[12px] tabular-nums" data-testid="time-preview">{{ preview.shown }}</span>
                    </div>
                </div>
            </section>

            <section class="flex flex-col gap-2" aria-labelledby="lens-storage-title">
                <h3 id="lens-storage-title" :class="SECTION_LABEL">
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path :d="DATABASE_ICON" />
                    </svg>
                    <span :class="SECTION_NAME">STORAGE</span><span>· what is kept and for how long</span>
                </h3>
                <dl :class="[CARD, 'grid grid-cols-[1fr_1fr_auto] max-md:grid-cols-1']">
                    <div class="flex flex-col gap-1 px-4 py-3">
                        <dt :class="[CARD_LABEL, 'text-[10px]']">STORED ENTRIES</dt>
                        <dd :class="STAT_VALUE">{{ settings ? formatCount(settings.stats.entries) : '—' }}</dd>
                    </div>
                    <div class="flex flex-col gap-1 border-l border-line px-4 py-3 max-md:border-t max-md:border-l-0">
                        <dt :class="[CARD_LABEL, 'text-[10px]']">DATABASE SIZE</dt>
                        <dd :class="STAT_VALUE">{{ settings ? formatBytes(settings.stats.bytes) : '—' }}</dd>
                    </div>
                    <div class="flex flex-col gap-1 border-l border-line px-4 py-3 max-md:border-t max-md:border-l-0">
                        <dt :class="[CARD_LABEL, 'text-[10px]']">OLDEST ENTRY</dt>
                        <dd class="pt-1 font-mono text-[13px] font-medium tabular-nums whitespace-nowrap">{{ oldest }}</dd>
                    </div>
                </dl>

                <div :class="[CARD, 'flex flex-col gap-3.5 p-4']" role="group" aria-labelledby="lens-pruning-title">
                    <div class="flex items-start gap-4">
                        <div class="grow">
                            <h4 id="lens-pruning-title" class="text-[13px] font-semibold">Scheduled pruning</h4>
                            <p class="text-[12px] text-fg-2">Automatically delete entries older than the retention period.</p>
                        </div>
                        <button
                            type="button"
                            role="switch"
                            class="relative h-6 w-[38px] shrink-0 cursor-pointer rounded-full transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                            :class="draft.enabled ? 'bg-accent' : 'bg-line'"
                            :aria-checked="draft.enabled"
                            aria-label="Automatically delete entries older than the retention period"
                            @click="draft.enabled = !draft.enabled"
                        >
                            <span class="absolute top-[3px] left-[3px] size-[18px] rounded-full bg-white shadow transition-transform" :class="{ 'translate-x-[14px]': draft.enabled }" />
                        </button>
                    </div>

                    <div class="flex flex-col gap-3.5" :class="{ 'opacity-50': !draft.enabled }">
                        <div :class="ROW">
                            <span :class="ROW_LABEL">Keep entries for</span>
                            <SegmentedControl v-model="hours" class="grow overflow-x-auto" :options="RETENTION_OPTIONS" label="Keep entries for" variant="tabs" />
                        </div>
                        <div :class="ROW">
                            <span :class="ROW_LABEL">Run</span>
                            <SegmentedControl v-model="frequency" class="grow overflow-x-auto" :options="FREQUENCY_OPTIONS" label="Run" variant="tabs" />
                        </div>
                        <label class="flex cursor-pointer items-center gap-2.5 text-[12px]">
                            <input v-model="draft.keep_exceptions" type="checkbox" class="size-4 cursor-pointer accent-accent" />
                            Keep unresolved exceptions until they are resolved
                        </label>
                        <div class="flex flex-col gap-1.5 rounded-lg border border-line bg-surface-muted px-3 py-2.5 text-[11px] text-fg-2">
                            <div class="flex items-center gap-4 pb-1">
                                <code class="grow font-mono text-[12px] break-all text-fg">{{ command }}</code>
                                <code class="shrink-0 font-mono text-[11px] text-muted">{{ cron }}</code>
                            </div>
                            <p v-if="nextRun">
                                Next run <span class="font-medium text-fg">{{ nextRun.local }}</span> ({{ nextRun.utc }} UTC)
                            </p>
                            <p v-else>Scheduled pruning is off</p>
                            <p v-if="lastRun">
                                Last run {{ lastRun.local }} ({{ lastRun.utc }} UTC) · removed {{ formatCount(lastRun.removed) }} entries
                            </p>
                            <p v-else>Last run · not run yet</p>
                            <p class="pt-1 text-muted">Schedules run in UTC on the server and are shown here in your timezone.</p>
                        </div>
                    </div>
                </div>
            </section>

            <section class="flex flex-col gap-2" aria-labelledby="lens-danger-title">
                <h3 id="lens-danger-title" :class="SECTION_LABEL">
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="text-danger-fg" aria-hidden="true">
                        <path :d="WARNING_ICON" />
                    </svg>
                    <span :class="[SECTION_NAME, 'text-danger-fg']">DANGER ZONE</span><span>· permanent actions</span>
                </h3>
                <div :class="[CARD, 'flex flex-col gap-3 p-4']">
                    <div>
                        <h4 class="text-[13px] font-semibold text-danger-fg">Delete all records now</h4>
                        <p class="text-[12px] text-fg-2">
                            Removes every recorded request, job, query, exception, log and outgoing request. This can't be undone.
                        </p>
                    </div>
                    <form class="flex flex-col gap-2.5 rounded-lg border border-danger/30 bg-danger-soft/50 p-3" @submit.prevent="deleteEverything">
                        <label for="lens-delete-confirmation" class="text-[11px] text-danger-fg">
                            <template v-if="canDelete">Type <strong class="font-mono font-semibold">delete</strong> to confirm</template>
                            <template v-else>Only an owner or admin can delete entries.</template>
                        </label>
                        <div class="flex gap-2 max-md:flex-col">
                            <input
                                id="lens-delete-confirmation"
                                v-model="typed"
                                type="text"
                                autocomplete="off"
                                spellcheck="false"
                                placeholder="delete"
                                :disabled="!canDelete"
                                class="h-9 min-w-0 grow rounded-lg border border-input-line bg-surface px-3 font-mono text-[12px] placeholder:text-placeholder focus:outline-2 focus:outline-offset-1 focus:outline-accent disabled:cursor-not-allowed"
                            />
                            <button
                                type="submit"
                                class="h-9 shrink-0 cursor-pointer rounded-lg bg-danger px-3 text-[12px] font-medium text-white hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-40"
                                :disabled="!deleteReady"
                            >
                                {{ deleting ? 'Deleting…' : `Delete ${formatCount(entries)} entries` }}
                            </button>
                        </div>
                    </form>
                </div>
            </section>
        </div>

        <footer class="flex shrink-0 items-center gap-2 border-t border-line px-5 py-3.5 max-md:flex-wrap">
            <p class="grow text-[11px] text-muted">
                Open from anywhere with <kbd class="ml-1 rounded border border-line px-1.5 py-px font-mono text-[11px] text-fg-2">,</kbd>
            </p>
            <button type="button" :class="[BUTTON, 'h-9 px-3.5 text-[12px]']" @click="emit('close')">Cancel</button>
            <button
                type="button"
                class="inline-flex h-9 cursor-pointer items-center rounded-lg bg-accent px-3.5 text-[12px] font-medium text-accent-fg hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50"
                :disabled="saving || !settings || !canDelete"
                @click="save"
            >
                {{ saving ? 'Saving…' : 'Save settings' }}
            </button>
        </footer>
    </dialog>
</template>
