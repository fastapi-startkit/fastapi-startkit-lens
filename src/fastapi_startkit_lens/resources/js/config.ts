import type { LensConfig } from '@lens/types'

export const config: LensConfig = JSON.parse(document.getElementById('lens-config')?.textContent ?? '{}')
