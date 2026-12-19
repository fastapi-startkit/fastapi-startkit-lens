<script setup lang="ts">
import { formatPrecise } from '@lens/format'
import { navigate, queriesPath, queryPath } from '@lens/router'
import type { SlowQuery } from '@lens/types'
import { CARD, CARD_LABEL, EMPTY } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ queries: SlowQuery[] | null; slowMs: number }>()

const rows = computed(() => {
    const top = (props.queries ?? []).slice(0, 3)
    const peak = Math.max(0, ...top.map((query) => query.max_ms))
    return top.map((query) => ({ ...query, width: peak ? `${(query.max_ms / peak) * 100}%` : '0', slow: query.max_ms >= props.slowMs }))
})
</script>

<template>
    <section :class="CARD" class="gap-3" aria-label="Slow queries">
        <div class="flex items-center justify-between">
            <span :class="CARD_LABEL">SLOW QUERIES</span>
            <a :href="queriesPath" class="text-[13px]" @click.prevent="navigate(queriesPath)">View all</a>
        </div>
        <ul v-if="rows.length" class="flex flex-col gap-4">
            <li v-for="query in rows" :key="query.family_hash">
                <a :href="queryPath(query.uuid)" class="flex flex-col gap-1.5 text-fg hover:text-fg" @click.prevent="navigate(queryPath(query.uuid))">
                    <span class="flex items-center justify-between gap-3 font-mono text-[13px]">
                        <span class="truncate hover:underline" :title="query.sql">{{ query.sql }}</span>
                        <span class="shrink-0 tabular-nums" :class="{ 'text-warn-fg': query.slow }">{{ formatPrecise(query.max_ms) }}</span>
                    </span>
                    <span class="h-[3px] rounded-full bg-line-soft">
                        <span class="block h-full rounded-full" :class="query.slow ? 'bg-warn' : 'bg-faint'" :style="{ width: query.width }" />
                    </span>
                </a>
            </li>
        </ul>
        <p v-else :class="EMPTY">{{ queries ? 'No queries recorded in this range.' : "Query statistics aren't aggregated yet." }}</p>
    </section>
</template>
