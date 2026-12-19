import assert from 'node:assert/strict'
import { test } from 'node:test'

import { attemptSpanDetail, bindingsText, spanSource, spanTitle } from '../src/fastapi_startkit_lens/resources/js/spanDetail.ts'

const span = (overrides = {}) => ({
    id: 'span-1',
    kind: 'query',
    label: 'select 1',
    parent: null,
    start_ms: 0,
    duration_ms: 4,
    ...overrides,
})

test('a job query span opens with its SQL and the detail link', () => {
    const detail = attemptSpanDetail({ ...span(), status: null }, '/lens/queries/span-1')
    assert.equal(detail.span.href, '/lens/queries/span-1')
    assert.deepEqual(detail.query, { uuid: 'span-1', sql: 'select 1' })
})

test('a job outgoing span opens without a query', () => {
    const outgoing = span({ kind: 'outgoing', label: 'GET https://api.example.test' })
    const detail = attemptSpanDetail({ ...outgoing, status: 200 }, '/lens/outgoing/span-1')
    assert.equal(detail.query, null)
    assert.equal(detail.span.label, 'GET https://api.example.test')
})

test('a query span is titled with its connection', () => {
    assert.equal(spanTitle(span(), { uuid: 'q', connection: 'postgres' }), 'QUERY · postgres')
    assert.equal(spanTitle(span({ kind: 'cache' }), null), 'CACHE')
})

test('the source falls back to the span label outside of queries', () => {
    assert.equal(spanSource(span(), { uuid: 'q', connection: 'postgres' }), 'postgres')
    assert.equal(spanSource(span(), null), '—')
    assert.equal(
        spanSource(span({ kind: 'outgoing', label: 'GET https://api.example.test/users' }), null),
        'GET https://api.example.test/users',
    )
    assert.equal(spanSource(span({ kind: 'middleware', label: '' }), null), '—')
})

test('bindings are shown only when the query carries some', () => {
    assert.equal(bindingsText(undefined), null)
    assert.equal(bindingsText(null), null)
    assert.equal(bindingsText([]), null)
    assert.equal(bindingsText({}), null)
    assert.equal(bindingsText([42, 'fr']), '[\n  42,\n  "fr"\n]')
    assert.equal(bindingsText({ id: 7 }), '{\n  "id": 7\n}')
})
