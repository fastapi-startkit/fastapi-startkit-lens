<script setup lang="ts">
import type { ExceptionUser } from '@lens/types'
import { CARD, CARD_LABEL } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ user: ExceptionUser }>()

const displayName = computed(() => props.user.name ?? `User ${props.user.id}`)
const initials = computed(() =>
    displayName.value
        .split(/\s+/)
        .map((word) => word[0])
        .join('')
        .slice(0, 2)
        .toUpperCase(),
)
</script>

<template>
    <section :class="CARD" aria-label="Authenticated user">
        <h2 class="text-base font-semibold">Authenticated user</h2>
        <div class="flex items-center gap-3">
            <span class="flex size-9 shrink-0 items-center justify-center rounded-full bg-avatar text-xs font-semibold text-avatar-fg">{{ initials }}</span>
            <span class="flex min-w-0 flex-col">
                <span class="truncate font-medium">{{ displayName }}</span>
                <span v-if="user.email" class="truncate font-mono text-xs text-muted">{{ user.email }}</span>
            </span>
        </div>
        <dl class="flex flex-col gap-3">
            <div class="flex items-baseline gap-2">
                <dt :class="CARD_LABEL">ID</dt>
                <span class="grow border-b border-dotted border-line" aria-hidden="true" />
                <dd class="font-mono text-xs">{{ user.id }}</dd>
            </div>
            <div v-if="user.tags?.length" class="flex items-baseline gap-2">
                <dt :class="CARD_LABEL">TAGS</dt>
                <span class="grow border-b border-dotted border-line" aria-hidden="true" />
                <dd class="flex gap-1.5">
                    <span v-for="tag in user.tags" :key="tag" class="rounded bg-row-selected px-1.5 py-px font-mono text-[11px] text-accent">{{ tag }}</span>
                </dd>
            </div>
        </dl>
    </section>
</template>
