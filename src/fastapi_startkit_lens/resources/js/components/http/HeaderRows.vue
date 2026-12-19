<script setup lang="ts">
import { EMPTY } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ headers: Record<string, string> | null | undefined }>()

const rows = computed(() => Object.entries(props.headers ?? {}).sort(([a], [b]) => a.localeCompare(b)))
</script>

<template>
    <p v-if="!rows.length" :class="EMPTY">No headers recorded.</p>
    <dl v-else class="flex flex-col font-mono text-xs">
        <div v-for="[name, value] in rows" :key="name" class="flex min-w-0 items-baseline gap-2 py-1">
            <dt class="shrink-0 text-muted">{{ name }}</dt>
            <span class="min-w-4 grow border-b border-dotted border-line" aria-hidden="true" />
            <dd class="max-w-[65%] text-right break-all text-fg-2">{{ value }}</dd>
        </div>
    </dl>
</template>
