<script setup lang="ts">
import NavLink from '@lens/components/NavLink.vue'
import SettingsModal from '@lens/components/SettingsModal.vue'
import { config } from '@lens/config'
import { loadExceptionGroups } from '@lens/exceptionGroup'
import DashboardPage from '@lens/pages/DashboardPage.vue'
import EntriesPage from '@lens/pages/EntriesPage.vue'
import ExceptionDetailPage from '@lens/pages/ExceptionDetailPage.vue'
import ExceptionsPage from '@lens/pages/ExceptionsPage.vue'
import LogsPage from '@lens/pages/LogsPage.vue'
import OutgoingCallPage from '@lens/pages/OutgoingCallPage.vue'
import OutgoingPage from '@lens/pages/OutgoingPage.vue'
import QueriesPage from '@lens/pages/QueriesPage.vue'
import QueryPage from '@lens/pages/QueryPage.vue'
import RequestDetailPage from '@lens/pages/RequestDetailPage.vue'
import JobDetailPage from '@lens/pages/JobDetailPage.vue'
import JobsPage from '@lens/pages/JobsPage.vue'
import RequestsPage from '@lens/pages/RequestsPage.vue'
import RouteDetailPage from '@lens/pages/RouteDetailPage.vue'
import {
    exceptionsPath,
    jobsPath,
    listPath,
    logsPath,
    navigate,
    outgoingPath,
    queriesPath,
    requestsPath,
    route,
} from '@lens/router'
import { isSettingsShortcut } from '@lens/pruneSettings'
import type { NavItem } from '@lens/types'
import { SETTINGS_ICON } from '@lens/ui'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const ICONS = {
    dashboard: 'M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z',
    exceptions: 'M12 3 2 21h20L12 3zM12 10v5M12 18h.01',
    activity: 'M3 12h4l3-8 4 16 3-8h4',
    logs: 'M4 6h16M4 12h16M4 18h10',
    lens: 'M3 14l2.5 4.5 4-2.3-2.5-4.4zM7 11.8l3 5.2 10-5.8-3-5.2zM13 16l2 5M11 16.5 9 21',
}
const WATCHER_ORDER = ['requests', 'jobs', 'queries', 'exceptions', 'logs', 'outgoing']
const EXCEPTION_BADGE_LIMIT = 100
const CHEVRON_UP_DOWN = 'M8 9l4-4 4 4M8 15l4 4 4-4'

const appName = config.app_name || 'Lens'
const environment = config.environment || ''
const userName = config.user?.name || 'Lens'
const initials = userName
    .split(/\s+/)
    .map((word) => word[0])
    .join('')
    .slice(0, 2)
    .toUpperCase()

const watchers = Object.entries(config.watchers ?? {})
const recordsEverything = watchers.length > 0 && watchers.every(([, on]) => on)
const recordedWatchers = WATCHER_ORDER.filter((name) => config.watchers?.[name]).join(', ') || 'nothing'
const recordingLabel = recordsEverything ? 'Recording all' : `Recording ${recordedWatchers}`
const statusLabel = config.user?.role ? `${config.user.role} · ${recordingLabel}` : recordingLabel

const exceptionCount = ref(0)
const settingsOpen = ref(false)
const activityOpen = ref(true)

const exceptionBadge = computed(() => {
    if (!exceptionCount.value) return null
    return exceptionCount.value >= EXCEPTION_BADGE_LIMIT ? `${EXCEPTION_BADGE_LIMIT - 1}+` : String(exceptionCount.value)
})

const topNav = computed<NavItem[]>(() => [
    { label: 'Dashboard', icon: ICONS.dashboard, href: listPath(null) },
    { label: 'Exceptions', icon: ICONS.exceptions, href: exceptionsPath, badge: exceptionBadge.value },
])

const activityNav: NavItem[] = [
    { label: 'Requests', href: requestsPath },
    { label: 'Jobs', href: jobsPath },
    { label: 'Queries', href: queriesPath },
    { label: 'Commands' },
    { label: 'Scheduled Tasks' },
    { label: 'Mail' },
    { label: 'Cache' },
    { label: 'Outgoing Requests', href: outgoingPath },
]

const logsNav: NavItem = { label: 'Logs', icon: ICONS.logs, href: logsPath }

const NAV_BY_ROUTE = {
    dashboard: listPath(null),
    requests: requestsPath,
    logs: logsPath,
    request: requestsPath,
    route: requestsPath,
    jobs: jobsPath,
    job: jobsPath,
    query: queriesPath,
    queries: queriesPath,
    exception: exceptionsPath,
    exceptions: exceptionsPath,
    outgoing: outgoingPath,
    'outgoing-call': outgoingPath,
}

const navCurrent = computed(() => (route.value.name === 'list' ? listPath(route.value.type) : NAV_BY_ROUTE[route.value.name]))

async function refreshExceptionCount() {
    exceptionCount.value = await loadExceptionGroups('24H')
        .then((exceptions) => exceptions.unresolved)
        .catch(() => 0)
}

function isTyping(target: EventTarget | null): boolean {
    return target instanceof HTMLElement && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))
}

function openSettingsFromKeyboard(event: KeyboardEvent) {
    if (settingsOpen.value || !isSettingsShortcut(event, isTyping(event.target))) return
    event.preventDefault()
    settingsOpen.value = true
}

onMounted(() => {
    refreshExceptionCount()
    window.addEventListener('keydown', openSettingsFromKeyboard)
})

onBeforeUnmount(() => window.removeEventListener('keydown', openSettingsFromKeyboard))
</script>

<template>
    <div class="flex min-h-screen max-md:flex-col">
        <aside class="sticky top-0 flex h-screen w-[260px] shrink-0 flex-col overflow-y-auto border-r border-line bg-surface px-3 py-4 max-md:static max-md:h-auto max-md:w-auto max-md:border-r-0 max-md:border-b">
            <a :href="config.base" class="flex items-center gap-3 border-b border-line-soft px-2 pt-1 pb-4 text-fg hover:text-fg" @click.prevent="navigate(config.base)">
                <span class="flex size-9 shrink-0 items-center justify-center rounded-[10px] bg-accent text-accent-fg">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path :d="ICONS.lens" />
                    </svg>
                </span>
                <span class="flex min-w-0 grow flex-col">
                    <span class="truncate font-semibold">{{ appName }}</span>
                    <span v-if="environment" class="text-xs text-muted">{{ environment }}</span>
                </span>
                <svg class="shrink-0 text-muted" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path :d="CHEVRON_UP_DOWN" />
                </svg>
            </a>

            <nav class="flex flex-col gap-0.5 pt-4 max-md:flex-row max-md:flex-wrap" aria-label="Lens">
                <NavLink v-for="item in topNav" :key="item.label" :item="item" :current="navCurrent" />
                <button
                    type="button"
                    class="flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-fg-2 hover:bg-surface-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent max-md:hidden"
                    :aria-expanded="activityOpen"
                    aria-controls="activity-nav"
                    @click="activityOpen = !activityOpen"
                >
                    <svg class="shrink-0" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path :d="ICONS.activity" />
                    </svg>
                    <span class="grow text-left">Activity</span>
                    <svg class="shrink-0 text-muted transition-transform" :class="{ '-rotate-90': !activityOpen }" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M6 9l6 6 6-6" />
                    </svg>
                </button>
                <div v-show="activityOpen" id="activity-nav" class="flex flex-col gap-0.5 pl-5 max-md:contents">
                    <NavLink v-for="item in activityNav" :key="item.label" :item="item" :current="navCurrent" />
                </div>
                <div class="pt-2 max-md:contents">
                    <NavLink :item="logsNav" :current="navCurrent" />
                </div>
            </nav>

            <button
                type="button"
                class="mt-auto mb-3 flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-fg-2 hover:bg-surface-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent max-md:mt-3"
                aria-keyshortcuts=","
                @click="settingsOpen = true"
            >
                <svg class="shrink-0" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path :d="SETTINGS_ICON" />
                </svg>
                <span class="grow text-left">Settings</span>
                <kbd class="rounded border border-line px-1.5 py-px font-mono text-[11px] text-muted">,</kbd>
            </button>

            <div class="flex items-center gap-3 border-t border-line-soft px-2 pt-4">
                <span class="relative flex size-9 shrink-0 items-center justify-center rounded-full bg-avatar text-xs font-semibold text-avatar-fg">
                    {{ initials }}
                    <span
                        class="absolute -right-px -bottom-px size-2.5 rounded-full ring-2 ring-success-ring"
                        :class="config.enabled ? 'bg-success' : 'bg-warn'"
                    />
                </span>
                <span class="flex min-w-0 grow flex-col">
                    <span class="truncate font-medium">{{ userName }}</span>
                    <span v-if="config.enabled" class="truncate text-xs text-muted" :title="statusLabel">{{ statusLabel }}</span>
                    <span v-else class="text-xs text-muted">Disabled — set LENS_ENABLED=true to start recording.</span>
                </span>
                <svg class="shrink-0 text-muted" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path :d="CHEVRON_UP_DOWN" />
                </svg>
            </div>
        </aside>

        <main class="min-w-0 grow px-8 pt-7 pb-16 max-md:px-4 max-md:pt-5 max-md:pb-12">
            <DashboardPage v-if="route.name === 'dashboard'" />
            <RequestsPage v-else-if="route.name === 'requests'" />
            <RouteDetailPage v-else-if="route.name === 'route'" :route-key="route.key" />
            <JobsPage v-else-if="route.name === 'jobs'" />
            <ExceptionsPage v-else-if="route.name === 'exceptions'" @changed="refreshExceptionCount" />
            <LogsPage v-else-if="route.name === 'logs'" />
            <JobDetailPage v-else-if="route.name === 'job'" :uuid="route.uuid" />
            <RequestDetailPage v-else-if="route.name === 'request'" :uuid="route.uuid" />
            <ExceptionDetailPage v-else-if="route.name === 'exception'" :uuid="route.uuid" />
            <QueriesPage v-else-if="route.name === 'queries'" :shape="route.shape" />
            <QueryPage v-else-if="route.name === 'query'" :uuid="route.uuid" />
            <OutgoingPage v-else-if="route.name === 'outgoing'" />
            <OutgoingCallPage v-else-if="route.name === 'outgoing-call'" :uuid="route.uuid" />
            <EntriesPage v-else :type="route.type" :entry="route.entry" />
        </main>

        <SettingsModal v-if="settingsOpen" @close="settingsOpen = false" />
    </div>
</template>
