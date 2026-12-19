<script setup lang="ts">
import { triggerKind, triggerLabel } from '@lens/outgoing'
import type { OutgoingTrigger } from '@lens/types'
import { computed } from 'vue'

const props = defineProps<{ trigger: OutgoingTrigger | null }>()

const KIND_CLASSES = {
    request: 'bg-tag-request text-tag-request-fg',
    job: 'bg-tag-job text-tag-job-fg',
    schedule: 'bg-tag-query text-tag-query-fg',
}

const kindClass = computed(() => (props.trigger ? KIND_CLASSES[props.trigger.type] : 'bg-surface-muted text-muted'))
</script>

<template>
    <span class="inline-flex min-w-0 items-center gap-1.5 font-mono text-xs">
        <span class="shrink-0 rounded px-1.5 py-px text-[10px] font-semibold tracking-[0.06em]" :class="kindClass">{{ triggerKind(trigger) }}</span>
        <span class="truncate" :class="trigger ? 'text-fg-2' : 'text-faint'" :title="triggerLabel(trigger)">{{ triggerLabel(trigger) }}</span>
    </span>
</template>
