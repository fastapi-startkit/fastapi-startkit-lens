import type { PruneFrequency } from '@lens/pruneSettings'
import type { TimeDisplay } from '@lens/timeDisplay'

export interface LensConfig {
    base: string
    types: string[]
    enabled: boolean
    watchers: Record<string, boolean>
    app_name?: string
    environment?: string
    display?: TimeDisplay
    user?: { name: string; role?: string }
}

export interface Entry {
    uuid: string
    type: string
    summary: string
    tags: string[]
    created_at: string
    content: Record<string, unknown>
    batch?: Entry[]
}

export interface QueryContent {
    sql?: string
    bindings?: unknown
    duration_ms?: number
    slow?: boolean
    connection?: string
}

export interface StatusCounts {
    ok: number
    client_error: number
    server_error: number
}

export interface Bucket extends StatusCounts {
    start: string
    avg_ms: number | null
    p95_ms?: number | null
}

export type RequestFilter = 'all' | 'errors' | 'slow'

export interface RouteStats extends StatusCounts {
    method: string
    path: string
    route: string | null
    count: number
    avg_ms: number | null
    p95_ms: number | null
    max_ms: number | null
}

export interface Duration {
    min: number | null
    max: number | null
    avg: number | null
    p95: number | null
}

export interface RequestSeries {
    range: { start: string; end: string }
    totals: StatusCounts & { count: number }
    duration: Duration
    buckets: Bucket[]
}

export interface RequestsDashboard extends RequestSeries {
    routes: RouteStats[]
}

export interface RouteSummary extends RequestSeries {
    users: string[]
    threshold_ms: number | null
}

export interface RouteKey {
    method: string
    route: string | null
}

export type StatusClass = keyof StatusCounts

export interface RequestQuery {
    range: string
    route: RouteKey
    user: string | null
    status: StatusClass | null
    minDurationMs: number | null
    search: string
    beforeId?: number
}

export interface RequestRow extends Entry {
    id: number
    method: string | null
    path: string | null
    route: string | null
    status_code: number | null
    duration_ms: number | null
    user_id: string | number | null
}

export interface RequestPage {
    total: number | null
    has_more: boolean
    entries: RequestRow[]
}

export interface NavItem {
    label: string
    icon?: string
    href?: string
    badge?: string | null
}

export type Health = 'healthy' | 'watch' | 'failing'

export interface RequestContent {
    method?: string
    path?: string
    route?: string | null
    status_code?: number
    duration_ms?: number
    user_id?: number | string | null
    handler?: string | null
    spans?: Span[]
    headers?: Record<string, string>
    payload?: unknown
    payload_truncated?: boolean
    payload_skipped?: string | null
    payload_size?: number | null
    response_headers?: Record<string, string>
    response?: unknown
    response_truncated?: boolean
    response_skipped?: string | null
    response_size?: number | null
    response_content_type?: string | null
}

export type SpanKind =
    'request' | 'middleware' | 'cache' | 'handler' | 'query' | 'serialize' | 'sending' | 'terminating' | 'exception' | 'outgoing'

export interface Span {
    id: string
    kind: SpanKind
    label: string
    parent: string | null
    start_ms: number | null
    duration_ms: number
    href?: string
}

export interface TimedQuery extends QueryContent {
    uuid: string
    offset_ms?: number | null
    family_hash?: string | null
}

export interface ComparedRequest {
    uuid: string
    status_code: number
    duration_ms: number
    database_ms: number
    created_at: string
    seconds_apart: number
    queries: { family_hash: string; duration_ms: number; compared_ms: number }[]
    explanation: string
}

export interface TimedException {
    uuid: string
    class: string | null
    message: string | null
    offset_ms: number | null
}

export interface TimedOutgoing {
    uuid: string
    method: string | null
    url: string | null
    host: string | null
    status: number | null
    duration_ms: number | null
    offset_ms: number | null
    error: string | null
}

export interface RequestContext {
    previous: string | null
    next: string | null
    queries: TimedQuery[]
    exceptions: TimedException[]
    outgoing?: TimedOutgoing[]
    comparison: ComparedRequest | null
}

export interface JobsDashboard {
    range: { start: string; end: string }
    totals: { processed: number; failed: number }
    duration: Duration
    buckets: { start: string; processed: number; failed: number; avg_ms: number | null; p95_ms: number | null }[]
    most_failing: { name: string; count: number } | null
}

export interface JobClass {
    name: string
    processed: number
    failed: number
    avg_ms: number | null
    p95_ms: number | null
    last_run: string
    queues: string[]
}

export type JobStatus = 'processed' | 'failed' | 'retrying'

export type JobFilter = 'all' | JobStatus

export interface JobRun extends Entry {
    id: number
    name: string
    status: JobStatus
    duration_ms: number | null
    attempt: number
    max_attempts: number
    queue: string | null
    exception_class: string | null
    error: string | null
    arguments: string | null
}

export interface JobRunPage {
    total: number | null
    has_more: boolean
    entries: JobRun[]
}

export interface AttemptSpan extends Omit<Span, 'kind'> {
    kind: Extract<SpanKind, 'query' | 'exception' | 'outgoing'>
    status: number | null
}

export interface JobAttempt {
    number: number
    started_at: string
    duration_ms: number
    status: JobStatus
    exception_class: string | null
    error: string | null
    spans: AttemptSpan[]
    spans_truncated: boolean
}

export interface JobRecentRun {
    uuid: string
    created_at: string
    status: JobStatus
    attempt: number
    max_attempts: number
    arguments: string | null
    duration_ms: number | null
    current: boolean
}

export interface JobPayload {
    args: unknown[]
    kwargs: Record<string, unknown>
}

export interface JobDetail {
    uuid: string
    name: string
    status: JobStatus
    attempt: number
    max_attempts: number
    queue: string | null
    connection: string | null
    timeout: number | null
    hostname: string | null
    total_ms: number
    failed_attempts: number
    last_attempt_at: string
    finished_at: string
    exception: { uuid: string | null; class: string | null; message: string | null; origin: string | null } | null
    dispatched_from: { uuid: string; method: string | null; path: string | null; route: string | null } | null
    payload: JobPayload | null
    retryable: boolean
    retried_at: string | null
    attempts: JobAttempt[]
    recent_runs: JobRecentRun[]
}

export interface RetryResult {
    retried: number
    skipped: number
    capped: boolean
}

export interface Retryable {
    count: number
    batch: number
}

export interface SlowQuery {
    family_hash: string
    uuid: string
    sql: string
    count: number
    avg_ms: number
    max_ms: number
}

export interface ExceptionGroup {
    family_hash: string | null
    uuid: string
    class: string
    message: string
    location: string | null
    count: number
    handled: number
    unhandled: number
    users: number
    last_seen: string
    resolved: boolean
    ignored: boolean
    sparkline: number[]
}

export type ExceptionGroupStatus = 'all' | 'handled' | 'unhandled' | 'resolved' | 'ignored'

export interface ExceptionGroupPage {
    groups: ExceptionGroup[]
    total: number
    unresolved: number
    ignored: number
}

export interface ExceptionBucket {
    start: string
    handled: number
    unhandled: number
}

export interface ExceptionsSummary {
    range: { start: string; end: string }
    totals: { count: number; handled: number; unhandled: number; users: number }
    buckets: ExceptionBucket[]
    users: { id: string; name: string | null }[]
}

export interface OverviewFrame {
    function: string | null
    file: string | null
    line: number | null
    is_vendor: boolean
}

export interface ExceptionOverview {
    uuid: string
    family_hash: string | null
    class: string | null
    message: string | null
    location: string | null
    first_seen: string | null
    last_seen: string | null
    total: number
    handled: number
    unhandled: number
    users: number
    resolved: boolean
    ignored: boolean
    frames: OverviewFrame[]
    latest: {
        uuid: string
        created_at: string
        kind: 'request' | 'job' | null
        target_uuid: string | null
        status: string | number | null
        duration_ms: number | null
    }
}

export type ThresholdMetric = 'query_ms' | 'request_p95_ms' | 'error_rate' | 'failed_jobs'

export interface Threshold {
    id: number
    metric: ThresholdMetric
    value: number
    label: string
    breaches: number
    current: number | null
}

export interface ExceptionContent {
    class?: string
    module?: string
    message?: string
    traceback?: string
    traceback_truncated?: boolean
    method?: string | null
    path?: string | null
    handled?: boolean
    user_id?: number | string | null
    frames?: Frame[]
    python_version?: string
    startkit_version?: string
    hostname?: string
    entrypoint?: string
}

export interface Frame {
    file: string
    line: number | null
    function: string
    args?: string
    code?: string
    is_vendor: boolean
    package?: string | null
    context?: { start: number; lines: string[] } | null
}

export interface ExceptionUser {
    id: number | string
    name?: string
    email?: string
    tags?: string[]
}

export interface ExceptionOccurrence {
    uuid: string
    created_at: string
    source: string
    message: string
    user: ExceptionUser | null
    request_uuid: string | null
}

export interface ExceptionGroupDetail {
    family_hash: string | null
    first_seen: string | null
    last_seen: string | null
    first_reported_in: string | null
    python_versions: string[]
    startkit_versions: string[]
    servers: string[]
    impacted_users: number | null
    occurrences_7d: number
    occurrences_24h: number
    buckets: { start: string; handled: number; unhandled: number }[]
    occurrences: ExceptionOccurrence[]
    user: ExceptionUser | null
    resolved_at: string | null
}

export type LogLevel = 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR'

export type LogSource = 'request' | 'job' | 'schedule' | 'command'

export interface LogRow {
    id: number
    uuid: string
    batch_id: string | null
    created_at: string
    level: LogLevel
    logger: string
    message: string
    context: Record<string, unknown> | null
    source: LogSource | null
    file: string | null
    line: number | null
    function: string | null
}

export interface LogPage {
    has_more: boolean
    entries: LogRow[]
}

export interface LogBucket {
    start: string
    debug: number
    info: number
    warning: number
    error: number
}

export interface LogsDashboard {
    range: { start: string; end: string }
    totals: { total: number; debug: number; info: number; warning: number; error: number }
    buckets: LogBucket[]
}

export interface LogRelated {
    request: {
        uuid: string
        method: string | null
        path: string | null
        route: string | null
        status_code: number | null
        user_id: string | number | null
    } | null
    exception: { uuid: string; class: string | null; message: string | null } | null
    job: { uuid: string; name: string | null; status: string | null } | null
}

export type CallFilter = 'all' | 'errors' | 'slow'

export interface OutgoingTrigger {
    type: 'request' | 'job' | 'schedule'
    uuid: string
    name: string | null
    attempt: number | null
    max_attempts: number | null
}

export interface OutgoingCall {
    uuid: string
    created_at: string
    method: string | null
    host: string | null
    url: string | null
    url_template: string | null
    status: number | null
    error: string | null
    duration_ms: number | null
    trigger: OutgoingTrigger | null
    current?: boolean
}

export interface HostStats {
    host: string
    count: number
    failed: number
    p95_ms: number | null
    health: Health
}

export interface OutgoingDashboard extends RequestSeries {
    hosts: HostStats[]
    slow_ms: number
    recent: OutgoingCall[]
}

export interface OutgoingTiming {
    dns: number | null
    connect: number | null
    tls: number | null
    waiting: number | null
    download: number | null
    reused: boolean
}

export type SkippedBody = 'binary' | 'html' | 'streamed' | 'file' | 'encoded'

export interface OutgoingContent {
    method: string
    url: string
    host: string
    path: string
    url_template: string
    status: number | null
    error: { class: string; message: string } | null
    duration_ms: number
    client: string
    source: string | null
    request_headers: Record<string, string>
    request_content_type: string | null
    request_size: number | null
    request_body: unknown
    request_body_skipped: SkippedBody | null
    response_headers: Record<string, string>
    response_content_type: string | null
    response_size: number | null
    response_body: unknown
    response_body_skipped: SkippedBody | null
    timing: OutgoingTiming | null
}

export interface OutgoingDetail {
    uuid: string
    created_at: string
    content: OutgoingContent
    trigger: OutgoingTrigger | null
    slowest_today: boolean
    slow_ms: number
    recent: OutgoingCall[]
}

export interface QueryParent {
    type: 'request' | 'job'
    uuid: string
    summary: string | null
}

export interface QueryBucket {
    count: number
    slow: number
}

export interface NPlusOne {
    family_hash: string
    sql: string | null
    count: number
    window_ms: number | null
    parent: QueryParent | null
}

export interface QueriesDashboard {
    range: { start: string; end: string }
    connection: string
    slow_ms: number
    totals: { count: number; avg_ms: number | null; max_ms: number | null; slow: number }
    buckets: QueryBucket[]
    n_plus_one: NPlusOne[]
}

export type QueryShapeSort = 'total' | 'slowest' | 'calls'

export interface QueryShape {
    family_hash: string
    sql: string | null
    verb: string | null
    calls: number
    avg_ms: number | null
    max_ms: number | null
    total_ms: number
    slow: boolean
}

export interface QueryShapePage {
    total: number
    shapes: QueryShape[]
}

export interface QuerySample {
    uuid: string
    created_at: string
    duration_ms: number | null
    slow: boolean
    parent: QueryParent | null
}

export interface QueryShapeDetail {
    family_hash: string
    sql: string
    calls: number
    avg_ms: number | null
    max_ms: number | null
    total_ms: number
    samples: QuerySample[]
}

export interface PruneScheduleState {
    enabled: boolean
    hours: number
    frequency: PruneFrequency
    keep_exceptions: boolean
    last_run_at: string | null
    last_removed: number | null
    next_run_at: string | null
    command: string
    cron: string
}

export interface LensSettings {
    stats: { entries: number; bytes: number; oldest_at: string | null }
    schedule: PruneScheduleState
    display: TimeDisplay
    can_delete: boolean
}
