import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
    BROWSER_TIMEZONE,
    browserTimeZone,
    CLOCK_OPTIONS,
    minuteIn,
    recordedIn,
    resolveTimeZone,
    runIn,
    timestampIn,
    timezoneOptions,
    UTC_DISPLAY,
    utcOffset,
    zoneIn,
    zoneLabel,
} from '../src/fastapi_startkit_lens/resources/js/timeDisplay.ts'

const RECORDED = new Date('2026-09-28T12:51:21Z')
const VANCOUVER_12 = { timezone: 'America/Vancouver', clock: '12h' }
const VANCOUVER_24 = { timezone: 'America/Vancouver', clock: '24h' }

test('the clock choices match the settings modal', () => {
    assert.deepEqual(
        CLOCK_OPTIONS.map((option) => option.label),
        ['12-hour (AM/PM)', '24-hour'],
    )
})

test('a 12-hour clock shows the hour without padding and the day period', () => {
    assert.equal(recordedIn(RECORDED, VANCOUVER_12), '2026-09-28 5:51:21 AM PDT')
    assert.equal(minuteIn(RECORDED, VANCOUVER_12), '28 Sep 5:51 AM PDT')
    assert.equal(timestampIn(RECORDED, VANCOUVER_12), '28 Sep 2026, 5:51:21 AM PDT')
})

test('a 24-hour clock pads the hour and drops the day period', () => {
    assert.equal(recordedIn(RECORDED, VANCOUVER_24), '2026-09-28 05:51:21 PDT')
    assert.equal(minuteIn(RECORDED, VANCOUVER_24), '28 Sep 05:51 PDT')
    assert.equal(timestampIn(RECORDED, VANCOUVER_24), '28 Sep 2026, 05:51:21 PDT')
    assert.equal(zoneIn(RECORDED, VANCOUVER_24), 'PDT')
})

test('the recorded moment is shown in UTC beside the preview', () => {
    assert.equal(recordedIn(RECORDED, UTC_DISPLAY), '2026-09-28 12:51:21 UTC')
})

test('a scheduled run names its weekday in the chosen zone and in UTC', () => {
    const sundayThree = new Date('2026-10-04T03:00:00Z')

    assert.equal(runIn(sundayThree, VANCOUVER_12), 'Sat 3 Oct 8:00 PM PDT')
    assert.equal(runIn(sundayThree, { timezone: 'UTC', clock: '12h' }), 'Sun 4 Oct 3:00 AM UTC')
    assert.equal(runIn(sundayThree, { timezone: 'UTC', clock: '24h' }), 'Sun 4 Oct 03:00 UTC')
})

test('the browser option follows the viewer zone', () => {
    assert.equal(resolveTimeZone(BROWSER_TIMEZONE), browserTimeZone())
    assert.equal(resolveTimeZone('Not/A_Zone'), 'UTC')
    assert.equal(resolveTimeZone('Europe/Paris'), 'Europe/Paris')
})

test('a zone without an abbreviation shows its offset once', () => {
    assert.equal(zoneLabel('Asia/Tokyo', RECORDED), 'Asia/Tokyo (UTC+9)')
    assert.equal(zoneLabel('Asia/Kolkata', RECORDED), 'Asia/Kolkata (UTC+5:30)')
})

test('zone labels carry the abbreviation and the UTC offset', () => {
    assert.equal(utcOffset('America/Vancouver', RECORDED), 'UTC-7')
    assert.equal(utcOffset('Asia/Kolkata', RECORDED), 'UTC+5:30')
    assert.equal(utcOffset('UTC', RECORDED), 'UTC+0')
    assert.equal(zoneLabel('America/Vancouver', RECORDED), 'America/Vancouver (PDT, UTC-7)')
})

test('the timezone list starts with the browser zone and always offers UTC', () => {
    const options = timezoneOptions(RECORDED, ['America/Vancouver'])

    assert.deepEqual(
        options.map((option) => option.value),
        [BROWSER_TIMEZONE, 'UTC', 'America/Vancouver'],
    )
    assert.equal(options[0].label, `Browser · ${zoneLabel(browserTimeZone(), RECORDED)}`)
})
