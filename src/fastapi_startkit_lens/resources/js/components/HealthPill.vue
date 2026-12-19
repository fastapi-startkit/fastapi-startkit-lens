<script setup lang="ts">
import type { Health } from '@lens/types'
import { HEALTH_CLASSES } from '@lens/ui'

defineProps<{ health: Health }>()
</script>

<template>
    <span class="rounded-full px-2 py-0.5 text-[11px] font-medium" :class="HEALTH_CLASSES[health]">{{ health }}</span>
</template>
