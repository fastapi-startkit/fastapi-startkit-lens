<script setup lang="ts">
import { formatTimestamp } from '@lens/format'
import type { ExceptionGroupDetail } from '@lens/types'
import { CARD_LABEL, PANEL } from '@lens/ui'
import { computed } from 'vue'

const props = defineProps<{ group: ExceptionGroupDetail }>()

const list = (values: string[]) => (values.length ? values.join(', ') : '—')

const facts = computed(() => [
    { label: 'LAST SEEN', value: formatTimestamp(props.group.last_seen) },
    { label: 'FIRST SEEN', value: formatTimestamp(props.group.first_seen) },
    { label: 'FIRST REPORTED IN', value: props.group.first_reported_in ?? '—' },
    { label: 'PYTHON VERSIONS', value: list(props.group.python_versions) },
    { label: 'STARTKIT VERSIONS', value: list(props.group.startkit_versions) },
    { label: 'IMPACTED USERS', value: props.group.impacted_users == null ? '—' : String(props.group.impacted_users) },
    { label: 'OCCURRENCES', value: `7 days ${props.group.occurrences_7d} · 24 hours ${props.group.occurrences_24h}` },
    { label: 'SERVERS', value: list(props.group.servers) },
])
</script>

<template>
    <dl :class="PANEL" class="flex flex-col gap-3.5 p-5" aria-label="Exception facts">
        <div v-for="fact in facts" :key="fact.label" class="flex min-w-0 items-baseline gap-2">
            <dt :class="CARD_LABEL" class="shrink-0">{{ fact.label }}</dt>
            <span class="min-w-4 grow border-b border-dotted border-line" aria-hidden="true" />
            <dd class="truncate font-mono text-xs" :title="fact.value">{{ fact.value }}</dd>
        </div>
    </dl>
</template>
