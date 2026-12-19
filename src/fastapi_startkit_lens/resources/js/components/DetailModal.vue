<script setup lang="ts">
import { useModalDialog } from '@lens/modal'
import { BUTTON } from '@lens/ui'
import { useId, useTemplateRef } from 'vue'

defineProps<{ closeLabel: string }>()
const emit = defineEmits<{ close: [] }>()

const titleId = useId()
const dialog = useTemplateRef<HTMLDialogElement>('dialog')
const backdrop = useModalDialog(dialog, () => emit('close'))
</script>

<template>
    <dialog
        ref="dialog"
        class="m-auto flex w-[760px] max-h-[calc(100dvh-32px)] max-w-[calc(100vw-32px)] flex-col overflow-hidden rounded-[16px] border border-line bg-surface p-0 text-fg shadow-[0_24px_64px_rgba(0,0,0,0.18)] backdrop:bg-black/40"
        :aria-labelledby="titleId"
        @cancel.prevent="emit('close')"
        @pointerdown="backdrop.pointerdown"
        @click="backdrop.click"
    >
        <header class="flex shrink-0 items-start gap-3 border-b border-line px-5 py-4">
            <div class="flex min-w-0 grow flex-col items-start gap-2">
                <h2 :id="titleId" class="flex max-w-full min-w-0 items-center gap-2 font-mono text-[15px] font-semibold">
                    <slot name="title" />
                </h2>
                <slot name="subtitle" />
            </div>
            <button type="button" :class="[BUTTON, 'size-8 shrink-0 justify-center px-0']" :aria-label="closeLabel" @click="emit('close')">
                <svg class="shrink-0" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
                    <path d="M6 6l12 12M18 6 6 18" />
                </svg>
            </button>
        </header>

        <div class="flex min-h-0 grow flex-col gap-5 overflow-y-auto overscroll-contain px-5 py-4">
            <slot />
        </div>
    </dialog>
</template>
