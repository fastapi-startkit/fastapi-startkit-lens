<script setup lang="ts">
import { formatMs } from '@lens/format'
import { navigate, requestsPath } from '@lens/router'
import type { RouteStats } from '@lens/types'
import { EMPTY, METHOD_CLASSES, PANEL, SECTION_TITLE } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ routes: RouteStats[] }>()

const LIMIT = 4

const slowest = computed(() =>
    [...props.routes]
        .filter((route) => route.p95_ms != null)
        .sort((a, b) => (b.p95_ms ?? 0) - (a.p95_ms ?? 0))
        .slice(0, LIMIT),
)
</script>

<template>
    <section :class="PANEL" aria-label="Slowest routes">
        <div class="flex items-center justify-between border-b border-line px-5 py-4">
            <h2 :class="SECTION_TITLE" class="text-base">Slowest routes</h2>
            <a :href="requestsPath" class="text-[13px]" @click.prevent="navigate(requestsPath)">All routes</a>
        </div>
        <table v-if="slowest.length" class="w-full font-mono text-[13px]">
            <thead class="sr-only">
                <tr>
                    <th scope="col">Method</th>
                    <th scope="col">Path</th>
                    <th scope="col">Average</th>
                    <th scope="col">P95</th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="route in slowest" :key="`${route.method} ${route.path}`" class="border-b border-row-line last:border-b-0">
                    <td class="w-20 py-3.5 pl-5" :class="METHOD_CLASSES[route.method] ?? 'text-fg-2'">{{ route.method }}</td>
                    <td class="max-w-0 truncate py-3.5" :title="route.path">{{ route.path }}</td>
                    <td class="w-24 py-3.5 text-right tabular-nums">{{ formatMs(route.avg_ms) }}</td>
                    <td class="w-24 py-3.5 pr-5 text-right text-warn-fg tabular-nums">{{ formatMs(route.p95_ms) }}</td>
                </tr>
            </tbody>
        </table>
        <p v-else :class="EMPTY">No requests recorded in this range.</p>
    </section>
</template>
