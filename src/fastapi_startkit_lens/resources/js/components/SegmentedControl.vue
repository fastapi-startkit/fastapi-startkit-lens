<script setup lang="ts" generic="T extends string">
defineProps<{
    options: { value: T; label: string; count?: number }[]
    label: string
    variant: 'solid' | 'tabs'
}>()

const selected = defineModel<T>({ required: true })
</script>

<template>
    <div class="flex gap-0.5 rounded-[10px] border border-line bg-surface p-[3px]" role="group" :aria-label="label">
        <button
            v-for="option in options"
            :key="option.value"
            type="button"
            class="h-[30px] min-w-11 shrink-0 cursor-pointer whitespace-nowrap rounded-[7px] px-3.5 text-[13px] font-medium focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
            :class="
                selected !== option.value
                    ? 'text-control hover:text-fg'
                    : variant === 'tabs'
                      ? 'bg-fg text-bg'
                      : 'bg-accent text-accent-fg'
            "
            :aria-pressed="selected === option.value"
            @click="selected = option.value"
        >
            {{ option.label }}
            <span v-if="option.count" class="ml-1 rounded bg-line px-1.5 py-px font-mono text-[11px] text-fg-2">{{
                option.count
            }}</span>
        </button>
    </div>
</template>
