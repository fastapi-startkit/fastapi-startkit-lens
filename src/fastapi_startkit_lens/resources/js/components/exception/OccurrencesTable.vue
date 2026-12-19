<script setup lang="ts">
import { formatTimestamp } from '@lens/format'
import { exceptionPath, navigate, requestPath } from '@lens/router'
import type { ExceptionOccurrence } from '@lens/types'
import { CARD_LABEL, CHIP, EMPTY, PANEL } from '@lens/ui'

defineProps<{ occurrences: ExceptionOccurrence[] }>()

const CELL = 'px-4 py-3'

const userLabel = (occurrence: ExceptionOccurrence) => occurrence.user?.email ?? occurrence.user?.name ?? (occurrence.user ? `user:${occurrence.user.id}` : 'guest')
const sourceKind = (occurrence: ExceptionOccurrence) => (occurrence.request_uuid || /^[A-Z]+ \//.test(occurrence.source) ? 'request' : 'job')
const target = (occurrence: ExceptionOccurrence) => (occurrence.request_uuid ? requestPath(occurrence.request_uuid) : exceptionPath(occurrence.uuid))
</script>

<template>
    <section class="flex flex-col gap-3" aria-label="Occurrences list">
        <h2 class="flex items-center gap-2 text-base font-semibold">
            <svg class="text-accent" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 3 2 21h20L12 3zM12 10v5M12 18h.01" /></svg>
            {{ occurrences.length }} {{ occurrences.length === 1 ? 'occurrence' : 'occurrences' }}
        </h2>
        <div :class="PANEL" class="overflow-x-auto">
            <p v-if="!occurrences.length" :class="EMPTY">No occurrences in this range.</p>
            <table v-else class="w-full min-w-[720px] text-left text-[13px]">
                <thead>
                    <tr :class="CARD_LABEL" class="border-b border-line">
                        <th :class="CELL" class="font-normal">DATE</th>
                        <th :class="CELL" class="font-normal">SOURCE</th>
                        <th :class="CELL" class="font-normal">MESSAGE</th>
                        <th :class="CELL" class="text-right font-normal">USER</th>
                    </tr>
                </thead>
                <tbody>
                    <tr
                        v-for="occurrence in occurrences"
                        :key="occurrence.uuid"
                        class="cursor-pointer border-b border-row-line last:border-b-0 hover:bg-surface-muted"
                        @click="navigate(target(occurrence))"
                    >
                        <td :class="CELL" class="font-mono text-xs whitespace-nowrap">{{ formatTimestamp(occurrence.created_at) }}</td>
                        <td :class="CELL" class="font-mono text-xs whitespace-nowrap">
                            <span :class="CHIP" class="mr-2">{{ sourceKind(occurrence) }}</span>{{ occurrence.source }}
                        </td>
                        <td :class="CELL" class="max-w-[320px] truncate font-mono text-xs" :title="occurrence.message">{{ occurrence.message }}</td>
                        <td :class="CELL" class="max-w-[200px] truncate text-right font-mono text-xs">
                            <a :href="target(occurrence)" class="text-fg" @click.prevent.stop="navigate(target(occurrence))">{{ userLabel(occurrence) }} ↗</a>
                        </td>
                    </tr>
                </tbody>
            </table>
        </div>
    </section>
</template>
