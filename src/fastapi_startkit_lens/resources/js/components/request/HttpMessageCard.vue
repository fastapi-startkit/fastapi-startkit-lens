<script setup lang="ts">
import BodyBlock from '@lens/components/http/BodyBlock.vue'
import HeaderRows from '@lens/components/http/HeaderRows.vue'
import SegmentedControl from '@lens/components/SegmentedControl.vue'
import type { RequestContent } from '@lens/types'
import { CARD_LABEL, PANEL, STATUS_BADGE_CLASSES, statusClass } from '@lens/ui'
import { computed, ref } from 'vue'

type Side = 'response' | 'request'

const props = defineProps<{ content: RequestContent; statusLabel: string }>()

const TABS: { value: Side; label: string }[] = [
    { value: 'response', label: 'Response' },
    { value: 'request', label: 'Request' },
]

const side = ref<Side>('response')

const message = computed(() =>
    side.value === 'response'
        ? {
              headers: props.content.response_headers,
              body: props.content.response,
              truncated: props.content.response_truncated,
              skipped: props.content.response_skipped,
              size: props.content.response_size,
              contentType: props.content.response_content_type,
          }
        : {
              headers: props.content.headers,
              body: props.content.payload,
              truncated: props.content.payload_truncated,
              skipped: props.content.payload_skipped ?? null,
              size: props.content.payload_size ?? null,
              contentType: props.content.headers?.['content-type'] ?? null,
          },
)
</script>

<template>
    <section :class="PANEL" class="flex flex-col gap-4 p-5" aria-label="Request and response">
        <div class="flex flex-wrap items-center justify-between gap-3">
            <SegmentedControl v-model="side" :options="TABS" label="Message" variant="tabs" />
            <span
                v-if="side === 'response'"
                class="rounded-full px-2.5 py-0.5 font-mono text-xs"
                :class="STATUS_BADGE_CLASSES[statusClass(content.status_code)]"
            >
                {{ statusLabel }}
            </span>
        </div>
        <div class="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] gap-5 max-[1100px]:grid-cols-1">
            <div class="flex min-w-0 flex-col gap-2">
                <h3 :class="CARD_LABEL">HEADERS</h3>
                <HeaderRows :headers="message.headers" />
            </div>
            <div class="flex min-w-0 flex-col gap-2">
                <h3 :class="CARD_LABEL">{{ side === 'response' ? 'RESPONSE BODY' : 'PAYLOAD' }}</h3>
                <BodyBlock
                    :body="message.body"
                    :truncated="message.truncated"
                    :skipped="message.skipped"
                    :size="message.size"
                    :content-type="message.contentType"
                />
            </div>
        </div>
        <p class="text-[11px] text-muted">Secret headers, keys, tokens and long digit strings are redacted.</p>
    </section>
</template>
