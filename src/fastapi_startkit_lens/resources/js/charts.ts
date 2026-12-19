import type { Bucket, StatusCounts } from '@lens/types'

export const CHART_WIDTH = 520
export const CHART_HEIGHT = 132

export type SegmentKind = 'ok' | 'warn' | 'err'

export interface BarSegment {
    kind: SegmentKind
    value: number
    height: string
}

const total = (counts: StatusCounts) => counts.ok + counts.client_error + counts.server_error

export function barSegments(buckets: Bucket[]): BarSegment[][] {
    const peak = Math.max(0, ...buckets.map(total))
    const height = (value: number) => (peak ? `${(value / peak) * 100}%` : '0')

    return buckets.map((bucket) =>
        [
            { kind: 'err' as const, value: bucket.server_error },
            { kind: 'warn' as const, value: bucket.client_error },
            { kind: 'ok' as const, value: bucket.ok },
        ]
            .filter((segment) => segment.value > 0)
            .map((segment) => ({ ...segment, height: height(segment.value) })),
    )
}

type DurationKey = 'avg_ms' | 'p95_ms'

interface Sample {
    x: number
    log: number
}

function samplesFor(buckets: Bucket[], key: DurationKey): Sample[] {
    const span = CHART_WIDTH / Math.max(buckets.length - 1, 1)
    return buckets.flatMap((bucket, index) => {
        const ms = bucket[key]
        return total(bucket) > 0 && ms != null ? [{ x: index * span, log: Math.log10(Math.max(ms, 0.1)) }] : []
    })
}

export function durationLines(buckets: Bucket[]): Record<DurationKey, string> {
    const series = { avg_ms: samplesFor(buckets, 'avg_ms'), p95_ms: samplesFor(buckets, 'p95_ms') }
    const logs = [...series.avg_ms, ...series.p95_ms].map((sample) => sample.log)
    const lo = Math.min(...logs)
    const hi = Math.max(...logs)
    const y = (log: number) =>
        hi === lo ? CHART_HEIGHT / 2 : CHART_HEIGHT - 6 - ((log - lo) / (hi - lo)) * (CHART_HEIGHT - 14)

    const path = (samples: Sample[]) => {
        if (!samples.length) return ''
        const points: [number, number][] =
            samples.length === 1
                ? [
                      [0, y(samples[0].log)],
                      [CHART_WIDTH, y(samples[0].log)],
                  ]
                : samples.map((sample) => [sample.x, y(sample.log)])
        return `M${points.map(([px, py]) => `${px.toFixed(1)} ${py.toFixed(1)}`).join(' L')}`
    }

    return { avg_ms: path(series.avg_ms), p95_ms: path(series.p95_ms) }
}
