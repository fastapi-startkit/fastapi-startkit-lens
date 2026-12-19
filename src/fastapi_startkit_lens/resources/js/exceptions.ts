import { parseTimestamp } from '@lens/format'
import type { Entry, ExceptionContent, ExceptionGroup, Frame } from '@lens/types'

const FRAME_LINE = /^\s*File "(.+)", line (\d+), in (.+)$/
const GROUP_PREFIX = /^(\s*\|)+ ?/
const CHAIN_SEPARATOR = /^(?:During handling of the above exception, another exception occurred|The above exception was the direct cause of the following exception):$/m
const CARET_LINE = /^\s*[~^]+\s*$/
const VENDOR_PATH = /(site-packages|dist-packages)\/|\/lib\/python\d|^<frozen /
const APP_ROOTS = ['/app/', '/packages/', '/routes/', '/bootstrap/', '/providers/', '/config/', '/tests/']

export interface FrameGroup {
    kind: 'app' | 'vendor'
    frames: Frame[]
    packages: string[]
}

function vendorPackage(file: string): string | null {
    const sitePackages = file.match(/(?:site|dist)-packages\/([^/]+)/)
    if (sitePackages) return sitePackages[1].replace(/\.py$/, '')
    return /\/lib\/python\d|^<frozen /.test(file) ? 'python' : null
}

function heuristicRelative(file: string): string {
    const root = APP_ROOTS.map((segment) => file.lastIndexOf(segment)).find((index) => index >= 0)
    return root == null ? file : file.slice(root + 1)
}

function commonDirectory(files: string[]): string {
    const directories = files.map((file) => file.slice(0, file.lastIndexOf('/') + 1))
    return directories.reduce((common, directory) => {
        let length = 0
        while (length < common.length && common[length] === directory[length]) length++
        return common.slice(0, common.lastIndexOf('/', length - 1) + 1)
    }, directories[0] ?? '')
}

function relativeTo(appFiles: string[]): (file: string) => string {
    const distinctDirectories = new Set(appFiles.map((file) => file.slice(0, file.lastIndexOf('/'))))
    if (distinctDirectories.size < 2) return heuristicRelative
    const root = commonDirectory(appFiles)
    return (file) => file.slice(root.length)
}

function dotted(file: string, fn: string): string {
    return file.endsWith('.py') && !file.startsWith('/') ? `${file.slice(0, -3).replaceAll('/', '.')}.${fn}` : fn
}

export function parseTraceback(traceback: string): Frame[] {
    const unwrapped = traceback
        .split('\n')
        .map((line) => line.replace(GROUP_PREFIX, ''))
        .join('\n')
    const lastBlock = unwrapped.split(CHAIN_SEPARATOR).at(-1) ?? ''
    const lines = lastBlock.split('\n')
    const appFiles = lines.flatMap((line) => {
        const file = line.match(FRAME_LINE)?.[1]
        return file && !VENDOR_PATH.test(file) ? [file] : []
    })
    const appRelative = relativeTo(appFiles)
    const frames: Frame[] = []

    lines.forEach((line, index) => {
        const match = line.match(FRAME_LINE)
        if (!match) return
        const [, rawFile, lineNumber, fn] = match
        const isVendor = VENDOR_PATH.test(rawFile)
        const file = isVendor ? rawFile : appRelative(rawFile)
        const next = lines[index + 1] ?? ''
        const code = !FRAME_LINE.test(next) && !CARET_LINE.test(next) && /^\s{4,}\S/.test(next) ? next.trim() : undefined
        frames.push({
            file,
            line: Number(lineNumber),
            function: isVendor ? fn : dotted(file, fn),
            code,
            is_vendor: isVendor,
            package: isVendor ? vendorPackage(rawFile) : null,
            context: null,
        })
    })

    return frames
}

export function groupFrames(frames: Frame[]): FrameGroup[] {
    return frames.reduce<FrameGroup[]>((groups, frame) => {
        const kind = frame.is_vendor ? 'vendor' : 'app'
        const last = groups.at(-1)
        if (kind === 'vendor' && last?.kind === 'vendor') {
            last.frames.push(frame)
            if (frame.package && !last.packages.includes(frame.package)) last.packages.push(frame.package)
            return groups
        }
        groups.push({ kind, frames: [frame], packages: frame.package ? [frame.package] : [] })
        return groups
    }, [])
}

export function summaryParts(summary: string): { class: string; message: string } {
    const separator = summary.indexOf(': ')
    return separator < 0 ? { class: summary, message: '' } : { class: summary.slice(0, separator), message: summary.slice(separator + 2) }
}

export function groupExceptionEntries(entries: Entry[], sinceMs: number): ExceptionGroup[] {
    const groups = new Map<string, ExceptionGroup>()
    for (const entry of entries) {
        if (parseTimestamp(entry.created_at) < sinceMs) continue
        const existing = groups.get(entry.summary)
        if (existing) {
            existing.count += 1
            continue
        }
        groups.set(entry.summary, {
            family_hash: null,
            uuid: entry.uuid,
            ...summaryParts(entry.summary),
            location: null,
            count: 1,
            handled: 0,
            unhandled: 1,
            users: 0,
            last_seen: entry.created_at,
            resolved: false,
            ignored: false,
            sparkline: [],
        })
    }
    return [...groups.values()]
}

export function exceptionMarkdown(content: ExceptionContent, frames: Frame[], request: string | null): string {
    const heading = `## ${content.class ?? 'Exception'}: ${content.message ?? ''}`.trim()
    const where = request ? `\n\n**Request:** \`${request}\`` : ''
    const versions = [content.python_version && `Python ${content.python_version}`, content.startkit_version && `startkit ${content.startkit_version}`].filter(Boolean)
    const runtime = versions.length ? `\n\n**Runtime:** ${versions.join(', ')}` : ''
    const trace = frames.length
        ? frames.map((frame) => `${frame.function} (${frame.file}:${frame.line ?? '?'})${frame.code ? `\n    ${frame.code}` : ''}`).join('\n')
        : (content.traceback ?? '')
    return `${heading}${where}${runtime}\n\n\`\`\`\n${trace}\n\`\`\`\n`
}
