<script setup lang="ts">
import type { FrameGroup } from '@lens/exceptions'
import { highlightPython } from '@lens/python'
import type { Frame } from '@lens/types'
import { ref } from 'vue'

const props = defineProps<{ groups: FrameGroup[]; entrypoint: string | null }>()

const FRAME_ROW = 'flex min-w-0 items-center gap-3 px-4 py-3 font-mono text-xs'
const TOGGLE = 'flex size-6 shrink-0 cursor-pointer items-center justify-center rounded-md border border-line text-muted hover:text-fg'

const culprit = props.groups.findLast((group) => group.kind === 'app')?.frames.at(-1) ?? null
const open = ref(new Set<Frame>(culprit ? [culprit] : []))
const openGroups = ref(new Set<FrameGroup>())

function toggle<T>(set: Set<T>, item: T): Set<T> {
    const next = new Set(set)
    if (next.has(item)) next.delete(item)
    else next.add(item)
    return next
}

const location = (frame: Frame) => `${frame.file}:${frame.line ?? '?'}`
const contextLines = (frame: Frame) => (frame.context?.lines ?? []).map((text, index) => ({ number: (frame.context?.start ?? 1) + index, html: highlightPython(text) }))
const expandable = (frame: Frame) => Boolean(frame.context?.lines.length || frame.code)
</script>

<template>
    <ol class="flex flex-col gap-2 p-4" aria-label="Stack trace">
        <template v-for="(group, groupIndex) in [...groups].reverse()" :key="groupIndex">
            <li v-if="group.kind === 'vendor'" class="rounded-[10px] border border-line bg-surface-muted">
                <div :class="FRAME_ROW" class="text-muted">
                    <svg class="shrink-0" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M3 7h6l2 2h10v10H3z" /></svg>
                    <span class="grow">{{ group.frames.length }} vendor {{ group.frames.length === 1 ? 'frame' : 'frames' }}</span>
                    <span class="truncate">{{ group.packages.join(' · ') }}</span>
                    <button type="button" :class="TOGGLE" :aria-expanded="openGroups.has(group)" aria-label="Toggle vendor frames" @click="openGroups = toggle(openGroups, group)">
                        <svg :class="{ 'rotate-180': openGroups.has(group) }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
                    </button>
                </div>
                <ul v-if="openGroups.has(group)" class="border-t border-line">
                    <li v-for="(frame, index) in [...group.frames].reverse()" :key="index" :class="FRAME_ROW" class="border-b border-line-soft text-fg-2 last:border-b-0">
                        <span class="grow truncate">{{ frame.function }}</span>
                        <span class="shrink-0 truncate text-muted">{{ location(frame) }}</span>
                    </li>
                </ul>
            </li>
            <li v-for="(frame, index) in [...group.frames].reverse()" v-else :key="`${groupIndex}-${index}`" class="overflow-hidden rounded-[10px] border border-line">
                <div :class="FRAME_ROW">
                    <span class="size-1.5 shrink-0 rounded-full bg-danger" aria-hidden="true" />
                    <span class="min-w-0 grow truncate">
                        <span class="text-accent">{{ frame.function }}</span>
                        <span v-if="frame.args" class="text-warn-fg"> ({{ frame.args }})</span>
                    </span>
                    <span class="shrink-0 text-fg-2">{{ location(frame) }}</span>
                    <button v-if="expandable(frame)" type="button" :class="TOGGLE" :aria-expanded="open.has(frame)" aria-label="Toggle source" @click="open = toggle(open, frame)">
                        <svg :class="{ 'rotate-180': open.has(frame) }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
                    </button>
                </div>
                <div v-if="open.has(frame)" class="overflow-x-auto border-t border-line py-2 font-mono text-xs/7">
                    <template v-if="frame.context?.lines.length">
                        <div
                            v-for="line in contextLines(frame)"
                            :key="line.number"
                            class="flex whitespace-pre"
                            :class="line.number === frame.line ? 'bg-code-line-hit shadow-[inset_3px_0_0_var(--color-danger)]' : ''"
                        >
                            <span class="w-14 shrink-0 pr-4 text-right text-faint select-none">{{ line.number }}</span>
                            <code class="hljs hljs-source grow bg-transparent! p-0!" v-html="line.html" />
                        </div>
                    </template>
                    <div v-else class="flex bg-code-line-hit whitespace-pre shadow-[inset_3px_0_0_var(--color-danger)]">
                        <span class="w-14 shrink-0 pr-4 text-right text-faint select-none">{{ frame.line }}</span>
                        <code class="hljs hljs-source grow bg-transparent! p-0!" v-html="highlightPython(frame.code ?? '')" />
                    </div>
                </div>
            </li>
        </template>
        <li v-if="entrypoint" :class="FRAME_ROW" class="rounded-[10px] border border-line text-fg-2">
            <span class="size-1.5 shrink-0 rounded-full bg-faint" aria-hidden="true" />
            <span class="grow">Entrypoint</span>
            <span class="truncate">{{ entrypoint }}</span>
        </li>
    </ol>
</template>
