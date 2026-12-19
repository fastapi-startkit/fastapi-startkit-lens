<script setup lang="ts">
import { exceptionPath, navigate } from '@lens/router'
import type { ExceptionOverview } from '@lens/types'
import { BUTTON, CARD_LABEL, PANEL, PRIMARY_BUTTON } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ overview: ExceptionOverview; busy: boolean }>()

defineEmits<{ ignore: []; resolve: [] }>()

const canChange = computed(() => Boolean(props.overview.family_hash) && !props.busy)
const detailsPath = computed(() => exceptionPath(props.overview.uuid))
const origin = (frame: ExceptionOverview['frames'][number]) => `${frame.file ?? '?'}:${frame.line ?? '?'}`
</script>

<template>
    <section :class="PANEL" class="flex flex-col overflow-hidden" aria-label="Selected exception group">
        <div class="flex flex-wrap items-start justify-between gap-4 border-b border-line p-5">
            <div class="flex min-w-0 flex-col gap-1 font-mono">
                <span class="truncate text-sm font-semibold" :title="overview.class ?? undefined">{{ overview.class ?? 'Exception' }}</span>
                <span v-if="overview.message" class="line-clamp-2 text-xs break-words text-fg-2">{{ overview.message }}</span>
                <span v-if="overview.location" class="truncate text-xs text-muted">{{ overview.location }}</span>
            </div>
            <div class="flex shrink-0 flex-wrap gap-2">
                <a :href="detailsPath" :class="BUTTON" @click.prevent="navigate(detailsPath)">
                    Open details
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7M8 7h9v9" /></svg>
                </a>
                <button type="button" :class="BUTTON" :disabled="!canChange" @click="$emit('ignore')">
                    {{ overview.ignored ? 'Stop ignoring' : 'Ignore' }}
                </button>
                <button type="button" :class="overview.resolved ? BUTTON : PRIMARY_BUTTON" :disabled="!canChange" @click="$emit('resolve')">
                    {{ overview.resolved ? 'Reopen' : 'Mark resolved' }}
                </button>
            </div>
        </div>
        <div :class="CARD_LABEL" class="border-b border-line px-5 py-3">STACK TRACE · APP FRAMES FIRST</div>
        <ol v-if="overview.frames.length" class="flex flex-col font-mono text-xs" aria-label="Stack trace">
            <li
                v-for="(frame, index) in overview.frames"
                :key="index"
                class="flex min-w-0 items-center gap-3 border-b border-row-line px-5 py-3 last:border-b-0"
                :class="frame.is_vendor ? 'bg-surface-muted text-muted' : 'text-fg'"
            >
                <span class="size-1.5 shrink-0 rounded-full" :class="frame.is_vendor ? 'bg-faint' : 'bg-danger'" aria-hidden="true" />
                <span class="min-w-0 grow truncate" :title="frame.function ?? undefined">{{ frame.function ?? '—' }}</span>
                <span class="max-w-[55%] shrink-0 truncate text-muted" :title="origin(frame)">{{ origin(frame) }}</span>
            </li>
        </ol>
        <p v-else class="px-5 py-6 text-[13px] text-muted">No stack trace was recorded for this exception.</p>
    </section>
</template>
