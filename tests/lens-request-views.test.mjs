import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
    DEFAULT_ROUTE_SORT,
    formatAgo,
    nextRouteSort,
    sortRoutes,
    userLabel,
} from '../src/fastapi_startkit_lens/resources/js/requestViews.ts'

const route = (path, overrides = {}) => ({
    method: 'GET',
    path,
    count: 1,
    client_error: 0,
    server_error: 0,
    avg_ms: 10,
    p95_ms: 10,
    max_ms: 10,
    ...overrides,
})

const paths = (routes) => routes.map((row) => `${row.method} ${row.path}`)

test('routes default to the busiest first', () => {
    const routes = [route('/a', { count: 2 }), route('/b', { count: 9 }), route('/c', { count: 5 })]

    assert.deepEqual(paths(sortRoutes(routes, DEFAULT_ROUTE_SORT)), ['GET /b', 'GET /c', 'GET /a'])
})

test('a numeric column sorts descending first and toggles', () => {
    const first = nextRouteSort(DEFAULT_ROUTE_SORT, 'p95_ms')
    assert.deepEqual(first, { key: 'p95_ms', direction: 'desc' })
    assert.deepEqual(nextRouteSort(first, 'p95_ms'), { key: 'p95_ms', direction: 'asc' })
})

test('the path column sorts alphabetically first, then by method', () => {
    const sort = nextRouteSort(DEFAULT_ROUTE_SORT, 'path')
    const routes = [route('/b'), route('/a', { method: 'POST' }), route('/a')]

    assert.deepEqual(sort, { key: 'path', direction: 'asc' })
    assert.deepEqual(paths(sortRoutes(routes, sort)), ['GET /a', 'POST /a', 'GET /b'])
})

test('routes without a timing sort below every timed route', () => {
    const routes = [route('/none', { max_ms: null }), route('/slow', { max_ms: 900 }), route('/fast', { max_ms: 4 })]

    assert.deepEqual(paths(sortRoutes(routes, { key: 'max_ms', direction: 'desc' })), [
        'GET /slow',
        'GET /fast',
        'GET /none',
    ])
})

test('sorting leaves the loaded routes untouched', () => {
    const routes = [route('/a', { count: 1 }), route('/b', { count: 2 })]

    sortRoutes(routes, DEFAULT_ROUTE_SORT)

    assert.deepEqual(paths(routes), ['GET /a', 'GET /b'])
})

test('a request age reads like the mockup', () => {
    const now = Date.parse('2026-09-28T12:52:00Z')

    assert.equal(formatAgo(now - 400, now), 'just now')
    assert.equal(formatAgo(now - 3_000, now), '3s ago')
    assert.equal(formatAgo(now - 3 * 60_000 - 5_000, now), '3m ago')
    assert.equal(formatAgo(now - 8 * 3_600_000, now), '8h ago')
    assert.equal(formatAgo(now - 2 * 86_400_000, now), '2d ago')
    assert.equal(formatAgo(now + 5_000, now), 'just now')
})

test('a request without a user is a guest', () => {
    assert.equal(userLabel(1), 'user:1')
    assert.equal(userLabel('42'), 'user:42')
    assert.equal(userLabel(null), 'guest')
    assert.equal(userLabel(undefined), 'guest')
})
