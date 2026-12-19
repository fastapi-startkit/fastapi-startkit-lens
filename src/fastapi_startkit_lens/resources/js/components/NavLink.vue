<script setup lang="ts">
import { navigate } from '@lens/router'
import type { NavItem } from '@lens/types'
import { computed } from 'vue'

const props = defineProps<{ item: NavItem; current: string }>()

const isCurrent = computed(() => props.item.href === props.current)
</script>

<template>
    <span
        v-if="!item.href"
        class="flex cursor-default items-center gap-2.5 rounded-lg px-2.5 py-2 text-faint max-md:py-1.5"
        aria-disabled="true"
        title="Not recorded yet"
    >
        <svg v-if="item.icon" class="shrink-0" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path :d="item.icon" />
        </svg>
        <span class="grow">{{ item.label }}</span>
    </span>
    <a
        v-else
        :href="item.href"
        class="flex items-center gap-2.5 rounded-lg px-2.5 py-2 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent max-md:py-1.5"
        :class="isCurrent ? 'bg-nav-active font-medium text-nav-active-fg hover:text-nav-active-fg' : 'text-fg-2 hover:bg-surface-muted hover:text-fg'"
        :aria-current="isCurrent ? 'page' : undefined"
        @click.prevent="navigate(item.href)"
    >
        <svg v-if="item.icon" class="shrink-0" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path :d="item.icon" />
        </svg>
        <span class="grow">{{ item.label }}</span>
        <span v-if="item.badge" class="rounded-full bg-danger-soft px-1.5 py-px font-mono text-[11px] font-medium text-danger-fg">
            {{ item.badge }}
        </span>
    </a>
</template>
