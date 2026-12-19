<script setup lang="ts">
import { formatQueryMs, formatTotalTime } from '@lens/format'
import { entryPath, navigate } from '@lens/router'
import type { NPlusOne } from '@lens/types'
import { BUTTON } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ detection: NPlusOne }>()

const parent = computed(() => props.detection.parent)
const parentLink = computed(() => (parent.value ? entryPath(parent.value) : null))
const origin = computed(() => parent.value?.summary || (parent.value ? `this ${parent.value.type}` : 'one batch'))
const repeats = computed(() => {
    const window = props.detection.window_ms
    return window == null
        ? `runs ${props.detection.count}×`
        : `runs ${props.detection.count}× in ${window < 1000 ? formatQueryMs(window) : formatTotalTime(window)}`
})
</script>

<template>
    <div class="flex items-center gap-3 rounded-[10px] border border-warn/40 bg-warn-soft px-4 py-3" role="alert">
        <svg
            class="shrink-0 text-warn"
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="currentColor"
            aria-hidden="true"
        >
            <path d="M12 3 1.5 21h21L12 3zm-1 7h2v5h-2v-5zm0 7h2v2h-2v-2z" />
        </svg>
        <div class="flex min-w-0 grow flex-col gap-0.5">
            <p class="truncate text-[13px] font-medium text-warn-fg">Possible N+1 in {{ origin }}</p>
            <p class="truncate font-mono text-xs text-warn-fg" :title="detection.sql ?? undefined">
                <template v-if="detection.sql">{{ detection.sql }} — </template>{{ repeats }}
            </p>
        </div>
        <a
            v-if="parent && parentLink"
            :href="parentLink"
            :class="BUTTON"
            class="shrink-0 border-warn/40 text-warn-fg"
            @click.prevent="navigate(parentLink)"
        >
            View {{ parent.type }}
        </a>
    </div>
</template>
