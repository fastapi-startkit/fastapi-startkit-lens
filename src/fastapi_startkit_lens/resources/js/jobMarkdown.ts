import { formatTimestamp } from '@lens/format'
import type { JobDetail } from '@lens/types'

export function jobMarkdown(job: JobDetail): string {
    const lines = [
        `# ${job.name}`,
        '',
        `- Status: ${job.status}`,
        `- Attempts: ${job.attempt} of ${job.max_attempts}`,
        `- Queue: ${job.queue ?? 'unknown'}`,
        `- Last attempt: ${formatTimestamp(job.last_attempt_at)}`,
    ]

    if (job.exception) {
        lines.push('', '## Exception', '', `${job.exception.class ?? 'Error'}: ${job.exception.message ?? ''}`.trim())
        if (job.exception.origin) lines.push('', `Raised at ${job.exception.origin}`)
    }

    if (job.payload) lines.push('', '## Payload (masked)', '', '```json', JSON.stringify(job.payload, null, 2), '```')

    return `${lines.join('\n')}\n`
}
