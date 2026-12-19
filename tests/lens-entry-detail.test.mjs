import assert from 'node:assert/strict'
import { test } from 'node:test'

import { entryContentJson, entrySql } from '../src/fastapi_startkit_lens/resources/js/entryDetail.ts'

const entry = (type, content) => ({
    uuid: 'entry-1',
    batch_id: 'batch-1',
    type,
    content,
    tags: [],
    created_at: '2026-10-19T10:00:00',
})

test('a query entry exposes its SQL and leaves it out of the content', () => {
    const query = entry('query', { sql: 'select 1', bindings: [1], time: 2 })
    assert.equal(entrySql(query), 'select 1')
    assert.deepEqual(JSON.parse(entryContentJson(query)), { bindings: [1], time: 2 })
})

test('other entries keep their whole content', () => {
    const log = entry('log', { sql: 'select 1', message: 'hi' })
    assert.equal(entrySql(log), null)
    assert.deepEqual(JSON.parse(entryContentJson(log)), { sql: 'select 1', message: 'hi' })
})

test('a blank query SQL is not shown as SQL', () => {
    const query = entry('query', { sql: '  ' })
    assert.equal(entrySql(query), null)
    assert.deepEqual(JSON.parse(entryContentJson(query)), { sql: '  ' })
})
