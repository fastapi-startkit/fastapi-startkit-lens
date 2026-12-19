<script setup lang="ts">
import HealthPill from '@lens/components/HealthPill.vue'
import Sparkline from '@lens/components/Sparkline.vue'
import type { Health } from '@lens/types'
import { CARD_LABEL, HEADLINE } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{
    label: string
    value: string
    detail: string
    health: Health | null
    trend: (number | null)[]
}>()

const tone = computed(() => (props.health === 'failing' ? 'danger' : props.health === 'watch' ? 'warn' : 'neutral'))
</script>

<template>
    <section class="flex min-w-0 flex-col gap-3 rounded-[14px] border border-line bg-surface p-5 shadow-[0_1px_2px_var(--color-shadow)]" :aria-label="label">
        <div class="flex items-center justify-between gap-2">
            <span :class="CARD_LABEL">{{ label.toUpperCase() }}</span>
            <HealthPill v-if="health" :health="health" />
        </div>
        <div class="flex items-end justify-between gap-3">
            <span :class="HEADLINE">{{ value }}</span>
            <Sparkline :values="trend" :tone="tone" :label="`${label} trend`" />
        </div>
        <span class="truncate text-xs text-muted" :title="detail">{{ detail }}</span>
    </section>
</template>
