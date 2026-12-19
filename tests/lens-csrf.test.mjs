import assert from 'node:assert/strict'
import { test } from 'node:test'

import { writeHeaders, xsrfToken } from '../src/fastapi_startkit_lens/resources/js/csrf.ts'

test('the xsrf token is read from the cookie and decoded', () => {
    assert.equal(xsrfToken('session=abc; XSRF-TOKEN=a%2Bb%3D; theme=dark'), 'a+b=')
    assert.equal(xsrfToken('XSRF-TOKEN=plain'), 'plain')
    assert.equal(xsrfToken('session=abc'), null)
    assert.equal(xsrfToken(''), null)
})

test('lens writes send the xsrf token beside the ajax header', () => {
    assert.deepEqual(writeHeaders('XSRF-TOKEN=token'), {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
        'X-XSRF-TOKEN': 'token',
    })
    assert.deepEqual(writeHeaders(''), { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' })
})
