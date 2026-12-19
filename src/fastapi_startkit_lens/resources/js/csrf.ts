const XSRF_COOKIE = 'XSRF-TOKEN='

export function xsrfToken(cookies: string): string | null {
    const cookie = cookies
        .split(';')
        .map((part) => part.trim())
        .find((part) => part.startsWith(XSRF_COOKIE))
    return cookie ? decodeURIComponent(cookie.slice(XSRF_COOKIE.length)) : null
}

export function writeHeaders(cookies: string): Record<string, string> {
    const token = xsrfToken(cookies)
    return {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
        ...(token ? { 'X-XSRF-TOKEN': token } : {}),
    }
}
