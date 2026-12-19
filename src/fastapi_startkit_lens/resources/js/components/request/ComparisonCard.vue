<script setup lang="ts">
import { formatPrecise, formatTimestamp } from '@lens/format'
import { navigate, requestPath } from '@lens/router'
import type { ComparedRequest } from '@lens/types'
import { CARD, EMPTY } from '@lens/ui'

defineProps<{ comparison: ComparedRequest | null; label: string }>()

function apart(seconds: number): string {
    const amount = Math.abs(seconds)
    return `${amount}s ${seconds >= 0 ? 'later' : 'earlier'}`
}
</script>

<template>
    <section :class="CARD" aria-label="Same route, same user">
        <h2 class="text-base font-semibold">Same route, same user</h2>
        <p v-if="!comparison" :class="EMPTY">No other request from this user on this route yet.</p>
        <template v-else>
            <a
                :href="requestPath(comparison.uuid)"
                class="flex items-center justify-between gap-3 rounded-[10px] border border-line px-4 py-3 text-fg hover:bg-surface-muted"
                @click.prevent="navigate(requestPath(comparison.uuid))"
            >
                <span class="flex min-w-0 flex-col gap-1 font-mono text-xs">
                    <span class="truncate">{{ label }} → {{ comparison.status_code }}</span>
                    <span class="text-muted">{{ formatTimestamp(comparison.created_at) }} · {{ apart(comparison.seconds_apart) }}</span>
                </span>
                <span class="shrink-0 font-mono text-xs text-success-fg">DB {{ formatPrecise(comparison.database_ms) }}</span>
            </a>
            <p class="text-[13px]/relaxed text-fg-2">{{ comparison.explanation }}</p>
        </template>
    </section>
</template>
