<script setup lang="ts">
import { errorMessage, fetchEntries } from '@lens/api'
import EntryDetailModal from '@lens/components/EntryDetailModal.vue'
import EntryRow from '@lens/components/EntryRow.vue'
import { config } from '@lens/config'
import { listPath, navigate } from '@lens/router'
import type { Entry } from '@lens/types'
import { computed, ref, watch } from 'vue'

const props = defineProps<{ type: string | null; entry: string | null }>()

const FILTER = 'cursor-pointer rounded-full border px-3 py-1 text-[13px] disabled:cursor-default'
const FILTER_ON = 'border-fg bg-fg text-bg'
const FILTER_OFF = 'border-line text-fg'

const entries = ref<Entry[]>([])
const inspecting = ref<string | null>(null)
const loading = ref(false)
const error = ref('')
let latest = 0

const filters = computed(() => [null, ...config.types])

async function load() {
    const ticket = ++latest
    loading.value = true
    error.value = ''
    try {
        const loaded = await fetchEntries(props.type)
        if (ticket === latest) entries.value = loaded
    } catch (e) {
        if (ticket === latest) error.value = errorMessage(e)
    } finally {
        if (ticket === latest) loading.value = false
    }
}

watch(() => props.type, load, { immediate: true })
watch(
    () => props.entry,
    (uuid) => (inspecting.value = uuid),
    { immediate: true },
)
</script>

<template>
    <section class="max-w-[1100px]">
        <h1 class="text-[26px] font-semibold tracking-[-0.01em]">Entries</h1>
        <div class="my-5 flex flex-wrap gap-2">
            <button
                v-for="filter in filters"
                :key="filter ?? 'all'"
                type="button"
                :class="[FILTER, type === filter ? FILTER_ON : FILTER_OFF]"
                @click="navigate(listPath(filter))"
            >
                {{ filter ?? 'all' }}
            </button>
            <button type="button" :class="[FILTER, FILTER_OFF]" :disabled="loading" @click="load">{{ loading ? 'loading…' : 'refresh' }}</button>
        </div>

        <p v-if="error" class="text-warn-fg">{{ error }}</p>
        <p v-else-if="!entries.length" class="py-6 text-muted">No entries recorded yet.</p>
        <ul v-else class="border-t border-line">
            <EntryRow v-for="item in entries" :key="item.uuid" :entry="item" show-time @open="inspecting = $event.uuid" />
        </ul>

        <EntryDetailModal v-if="inspecting" :uuid="inspecting" @close="inspecting = null" />
    </section>
</template>
