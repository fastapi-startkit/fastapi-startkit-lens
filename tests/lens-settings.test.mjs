import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
    canConfirmDelete,
    formatBytes,
    FREQUENCY_OPTIONS,
    isSettingsShortcut,
    nextPruneRun,
    pruneCommand,
    pruneCron,
    RETENTION_OPTIONS,
} from '../src/fastapi_startkit_lens/resources/js/pruneSettings.ts'

const SUNDAY_THREE_TEN = new Date('2026-10-18T03:10:00Z')
const draft = (overrides) => ({ enabled: true, hours: 48, frequency: 'daily', keep_exceptions: true, ...overrides })
const key = (overrides) => ({ key: ',', metaKey: false, ctrlKey: false, altKey: false, ...overrides })

test('the retention and run choices match the settings modal', () => {
    assert.deepEqual(
        RETENTION_OPTIONS.map((option) => option.label),
        ['24 hours', '48 hours', '7 days'],
    )
    assert.deepEqual(
        RETENTION_OPTIONS.map((option) => option.value),
        ['24', '48', '168'],
    )
    assert.deepEqual(
        FREQUENCY_OPTIONS.map((option) => option.label),
        ['Hourly', 'Daily 03:00', 'Weekly · Sun 03:00'],
    )
})

test('the preview shows the exact prune command and its cron', () => {
    assert.equal(pruneCommand(draft()), 'lens:prune --hours=48 --keep-exceptions')
    assert.equal(pruneCommand(draft({ hours: 168, keep_exceptions: false })), 'lens:prune --hours=168')
    assert.equal(pruneCron('hourly'), '0 * * * *')
    assert.equal(pruneCron('daily'), '0 3 * * *')
    assert.equal(pruneCron('weekly'), '0 3 * * 0')
})

test('the next run follows the chosen frequency in UTC', () => {
    assert.equal(nextPruneRun(draft({ frequency: 'hourly' }), SUNDAY_THREE_TEN).toISOString(), '2026-10-18T04:00:00.000Z')
    assert.equal(nextPruneRun(draft({ frequency: 'daily' }), SUNDAY_THREE_TEN).toISOString(), '2026-10-19T03:00:00.000Z')
    assert.equal(nextPruneRun(draft({ frequency: 'weekly' }), SUNDAY_THREE_TEN).toISOString(), '2026-10-25T03:00:00.000Z')
    assert.equal(nextPruneRun(draft({ enabled: false }), SUNDAY_THREE_TEN), null)
})

test('deleting everything needs the word delete', () => {
    assert.equal(canConfirmDelete('delete'), true)
    assert.equal(canConfirmDelete('  delete '), true)
    assert.equal(canConfirmDelete('Delete'), false)
    assert.equal(canConfirmDelete(''), false)
})

test('the database size reads in binary units', () => {
    assert.equal(formatBytes(512), '512 B')
    assert.equal(formatBytes(8192), '8.0 KB')
    assert.equal(formatBytes(432_013_312), '412.0 MB')
})

test('a bare comma opens settings unless the user is typing or holding a modifier', () => {
    assert.equal(isSettingsShortcut(key(), false), true)
    assert.equal(isSettingsShortcut(key(), true), false)
    assert.equal(isSettingsShortcut(key({ metaKey: true }), false), false)
    assert.equal(isSettingsShortcut(key({ ctrlKey: true }), false), false)
    assert.equal(isSettingsShortcut(key({ key: '.' }), false), false)
})
