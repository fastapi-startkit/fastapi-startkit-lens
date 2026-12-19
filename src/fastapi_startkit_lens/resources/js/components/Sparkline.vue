<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ values: (number | null)[]; tone: 'neutral' | 'warn' | 'danger'; label: string }>()

const WIDTH = 104
const HEIGHT = 28
const TONE_CLASSES = { neutral: 'stroke-control', warn: 'stroke-warn', danger: 'stroke-danger' }

const path = computed(() => {
    const points = props.values.flatMap((value, index) => (value == null ? [] : [{ index, value }]))
    if (points.length < 2) return ''
    const peak = Math.max(...points.map((point) => point.value))
    const floor = Math.min(...points.map((point) => point.value))
    const step = WIDTH / Math.max(props.values.length - 1, 1)
    const y = (value: number) => (peak === floor ? HEIGHT / 2 : HEIGHT - 2 - ((value - floor) / (peak - floor)) * (HEIGHT - 4))
    return `M${points.map((point) => `${(point.index * step).toFixed(1)} ${y(point.value).toFixed(1)}`).join(' L')}`
})
</script>

<template>
    <svg class="h-7 w-[104px] shrink-0" :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" preserveAspectRatio="none" role="img" :aria-label="label">
        <path v-if="path" class="fill-none stroke-[1.5]" :class="TONE_CLASSES[tone]" stroke-linejoin="round" stroke-linecap="round" :d="path" vector-effect="non-scaling-stroke" />
    </svg>
</template>
