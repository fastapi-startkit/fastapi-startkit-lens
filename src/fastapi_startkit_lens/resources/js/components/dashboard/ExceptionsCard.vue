<script setup lang="ts">
import { formatTimestamp } from '@lens/format'
import { exceptionPath, navigate } from '@lens/router'
import type { ExceptionGroup } from '@lens/types'
import { CARD, CARD_LABEL, EMPTY } from '@lens/ui'

defineProps<{ groups: ExceptionGroup[]; unresolved: number }>()
</script>

<template>
    <section :class="CARD" class="gap-3" aria-label="Exceptions">
        <div class="flex items-center justify-between">
            <span :class="CARD_LABEL">EXCEPTIONS</span>
            <span v-if="unresolved" class="rounded-full bg-danger-soft px-2 py-0.5 text-[11px] font-medium text-danger-fg">{{ unresolved }} new</span>
        </div>
        <ul v-if="groups.length" class="flex flex-col">
            <li v-for="group in groups.slice(0, 3)" :key="group.uuid" class="border-b border-line-soft py-2.5 first:pt-0 last:border-b-0">
                <a :href="exceptionPath(group.uuid)" class="flex flex-col gap-1 text-fg hover:text-fg" @click.prevent="navigate(exceptionPath(group.uuid))">
                    <span class="truncate font-mono text-[13px] hover:underline" :title="group.message">{{ group.class }}</span>
                    <span class="truncate text-xs text-muted">
                        {{ [group.location,`${group.count} ${group.count === 1 ? 'event' : 'events'}`, formatTimestamp(group.last_seen)].filter(Boolean).join(' · ') }}
                    </span>
                </a>
            </li>
        </ul>
        <p v-else :class="EMPTY">No exceptions in this range.</p>
    </section>
</template>
