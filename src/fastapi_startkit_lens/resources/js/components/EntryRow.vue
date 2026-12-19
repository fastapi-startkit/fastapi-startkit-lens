<script setup lang="ts">
import { formatTimestamp } from '@lens/format'
import type { Entry } from '@lens/types'

defineProps<{ entry: Entry; showTime?: boolean }>()
defineEmits<{ open: [entry: Entry] }>()

const TAG_CLASSES: Record<string, string> = {
    request: 'bg-tag-request text-tag-request-fg',
    exception: 'bg-tag-exception text-tag-exception-fg',
    query: 'bg-tag-query text-tag-query-fg',
    job: 'bg-tag-job text-tag-job-fg',
}
</script>

<template>
    <li class="border-b border-line">
        <button type="button" class="flex w-full cursor-pointer items-center gap-3 px-1 py-2.5 text-left hover:bg-surface" @click="$emit('open', entry)">
            <span class="flex-none rounded px-2 py-px text-[11px] font-semibold uppercase" :class="TAG_CLASSES[entry.type]">{{ entry.type }}</span>
            <span class="min-w-0 flex-1 truncate font-mono text-[13px]">{{ entry.summary }}</span>
            <span class="flex flex-none gap-1">
                <span v-for="tag in entry.tags" :key="tag" class="rounded border border-line px-1.5 text-[11px] text-muted">{{ tag }}</span>
            </span>
            <span v-if="showTime" class="flex-none text-xs text-muted">{{ formatTimestamp(entry.created_at) }}</span>
        </button>
    </li>
</template>
