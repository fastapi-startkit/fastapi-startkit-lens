import hljs from 'highlight.js/lib/core'
import sqlLanguage from 'highlight.js/lib/languages/sql'
import { formatDialect, postgresql, sql } from 'sql-formatter'

const REDACTED = '[redacted]'
const KEYWORDS_MISSING_FROM_HIGHLIGHTER = ['limit']
const PLACEHOLDER = /'(?:[^']|'')*'|"(?:[^"]|"")*"|\$(\d+)|%\((\w+)\)s|%s|\?|(?<!:):(\w+)/g

hljs.registerLanguage('sql', sqlLanguage)
const sqlKeywords = hljs.getLanguage('sql')?.keywords as { keyword?: string[] } | undefined
sqlKeywords?.keyword?.push(...KEYWORDS_MISSING_FROM_HIGHLIGHTER)

type Bindings = Record<string, unknown> | unknown[]

function sqlLiteral(value: unknown): string {
    if (value === null) return 'NULL'
    if (typeof value === 'boolean') return value ? 'TRUE' : 'FALSE'
    if (typeof value === 'number') return Number.isFinite(value) ? String(value) : `'${value}'`
    if (value === REDACTED) return `'${REDACTED}'`
    return `'${String(value).replace(/'/g, "''")}'`
}

function firstRow(bindings: unknown): unknown {
    return Array.isArray(bindings) && bindings.length && typeof bindings[0] === 'object' && bindings[0] !== null
        ? bindings[0]
        : bindings
}

function namedBindings(bindings: unknown): Record<string, unknown> {
    if (bindings && typeof bindings === 'object' && !Array.isArray(bindings)) return bindings as Record<string, unknown>

    return Object.fromEntries(
        (Array.isArray(bindings) ? bindings : [])
            .filter((item): item is string => typeof item === 'string' && /^\w+=/.test(item))
            .map((item) => [item.slice(0, item.indexOf('=')), item.slice(item.indexOf('=') + 1)]),
    )
}

function interpolate(text: string, bindings: unknown): string {
    const row = firstRow(bindings)
    const positional: unknown[] = Array.isArray(row) ? row : []
    const named = namedBindings(row)
    let ordinal = 0

    return text.replace(PLACEHOLDER, (token, dollar?: string, pyformat?: string, colon?: string) => {
        if (token.startsWith("'") || token.startsWith('"')) return token

        const replace = (container: Bindings, key: string | number) =>
            Object.prototype.hasOwnProperty.call(container, key)
                ? sqlLiteral((container as Record<string | number, unknown>)[key])
                : token

        if (dollar !== undefined) return replace(positional, Number(dollar) - 1)
        if (pyformat !== undefined) return replace(named, pyformat)
        if (colon !== undefined) return replace(named, colon)
        return replace(positional, ordinal++)
    })
}

function formatSql(text: string): string {
    for (const dialect of [postgresql, sql]) {
        try {
            return formatDialect(text, { dialect, keywordCase: 'lower', tabWidth: 2 })
        } catch {
            continue
        }
    }
    return text
}

export function prettySql(text: string, bindings: unknown): string {
    return formatSql(interpolate(text, bindings))
}

export function highlightSql(text: string): string {
    return hljs.highlight(text, { language: 'sql' }).value
}
