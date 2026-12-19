import assert from 'node:assert/strict'
import { test } from 'node:test'

import { backdropDismissal, lockScroll } from '../src/fastapi_startkit_lens/resources/js/modal.ts'

const dialog = { name: 'dialog' }
const sql = { name: 'sql' }
const on = (target) => ({ target, currentTarget: dialog })

function tracked() {
    let dismissals = 0
    const handlers = backdropDismissal(() => (dismissals += 1))
    return { handlers, dismissals: () => dismissals }
}

test('a press and release on the backdrop dismisses the modal', () => {
    const { handlers, dismissals } = tracked()
    handlers.pointerdown(on(dialog))
    handlers.click(on(dialog))
    assert.equal(dismissals(), 1)
})

test('a selection dragged from the content onto the backdrop keeps the modal open', () => {
    const { handlers, dismissals } = tracked()
    handlers.pointerdown(on(sql))
    handlers.click(on(dialog))
    assert.equal(dismissals(), 0)
})

test('a press on the backdrop released inside the content keeps the modal open', () => {
    const { handlers, dismissals } = tracked()
    handlers.pointerdown(on(dialog))
    handlers.click(on(sql))
    assert.equal(dismissals(), 0)
})

test('a backdrop press is used once', () => {
    const { handlers, dismissals } = tracked()
    handlers.pointerdown(on(dialog))
    handlers.click(on(dialog))
    handlers.click(on(dialog))
    assert.equal(dismissals(), 1)
})

test('the scroll lock hides overflow and restores the previous value', () => {
    const root = { style: { overflow: 'auto' } }
    const unlock = lockScroll(root)
    assert.equal(root.style.overflow, 'hidden')
    unlock()
    assert.equal(root.style.overflow, 'auto')
})

test('nested scroll locks restore in order', () => {
    const root = { style: { overflow: '' } }
    const unlockOuter = lockScroll(root)
    const unlockInner = lockScroll(root)
    unlockInner()
    assert.equal(root.style.overflow, 'hidden')
    unlockOuter()
    assert.equal(root.style.overflow, '')
})
