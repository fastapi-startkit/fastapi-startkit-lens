<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
    body: unknown
    truncated?: boolean
    skipped?: string | null
    size?: number | null
    contentType?: string | null
}>()

const SKIPPED_LABELS: Record<string, string> = {
    binary: 'Binary body',
    html: 'HTML body',
    streamed: 'Streamed body',
    file: 'File body',
    encoded: 'Compressed body',
}

const text = computed(() => {
    if (props.body == null) return null
    return typeof props.body === 'string' ? props.body : JSON.stringify(props.body, null, 2)
})

const marker = computed(() => {
    if (!props.skipped) return null
    const parts = [props.contentType, props.size == null ? null : formatBytes(props.size)].filter(Boolean)
    return `[${SKIPPED_LABELS[props.skipped] ?? props.skipped}${parts.length ? ` · ${parts.join(' · ')}` : ''}]`
})

function formatBytes(bytes: number): string {
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
</script>

<template>
    <p v-if="marker" class="rounded-lg bg-surface-muted p-3 font-mono text-xs text-muted">{{ marker }}</p>
    <p v-else-if="text == null" class="text-[13px] text-muted">No body was recorded.</p>
    <details v-else open class="group flex flex-col gap-2">
        <summary class="cursor-pointer font-mono text-[11px] tracking-[0.06em] text-muted select-none hover:text-fg">
            BODY<span v-if="size != null"> · {{ formatBytes(size) }}</span>
        </summary>
        <pre class="mt-2 max-h-96 overflow-auto rounded-lg bg-surface-muted p-3 font-mono text-xs">{{ text }}</pre>
        <p v-if="truncated" class="mt-2 rounded-lg bg-warn-soft px-3 py-1.5 text-[11px] text-warn-fg">
            Truncated: only the first part of the body was recorded.
        </p>
    </details>
</template>
