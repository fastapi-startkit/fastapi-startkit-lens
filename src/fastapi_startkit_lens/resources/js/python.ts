import hljs from 'highlight.js/lib/core'
import pythonLanguage from 'highlight.js/lib/languages/python'

hljs.registerLanguage('python', pythonLanguage)

export function highlightPython(line: string): string {
    return hljs.highlight(line, { language: 'python', ignoreIllegals: true }).value
}
