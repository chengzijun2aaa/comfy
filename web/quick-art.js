// Clean editorial poster graphics used only when a template has no real sample photo yet.
const PALETTES = {
  S: ['#f4f7fb', '#c7d2e2', '#263042'],
  Q: ['#f7e1d3', '#c88c7f', '#3d252b'],
  D: ['#d7e6e1', '#699993', '#1c3437'],
  T: ['#cfe0f2', '#648cb5', '#1b2d42'],
  J: ['#dce3ed', '#6e7f99', '#1e2736'],
  M: ['#d9dde3', '#6b7585', '#1f252e'],
  W: ['#fbe4e6', '#cc9aa2', '#4a2e38'],
  A: ['#f0dfc4', '#b57b5b', '#422520'],
  F: ['#eedcc2', '#a87d63', '#3c2920'],
  N: ['#efe5db', '#b59985', '#3d302a'],
  G: ['#e9edf3', '#8f9eb3', '#232c3b'],
  Y: ['#f6dcc2', '#c8834d', '#47281a'],
  I: ['#e8e3d6', '#9e977f', '#2f3228'],
  U: ['#f8e8cc', '#c9a06c', '#453120'],
  Z: ['#f5d9cf', '#c26c63', '#431f24'],
  C: ['#dce4f7', '#6c79b5', '#232445'],
  V: ['#cddaf0', '#5470a8', '#15203b'],
}

export function cover(t) {
  const [light, mid, dark] = PALETTES[t.group] || PALETTES.Q
  const n = parseInt(String(t.code || '1').slice(1), 10) || 1
  const cx = 65 + (n * 43) % 170
  const cy = 42 + (n * 29) % 86
  const ratio = t.ratio || '3:4'
  const gid = `g_${String(t.id || t.code).replace(/[^a-zA-Z0-9_]/g, '')}`
  return `<svg viewBox="0 0 300 170" aria-hidden="true" preserveAspectRatio="xMidYMid slice">
    <defs>
      <linearGradient id="${gid}" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="${mid}"/>
        <stop offset="100%" stop-color="${dark}"/>
      </linearGradient>
      <radialGradient id="${gid}_r" cx="${cx/300}" cy="${cy/170}" r="0.65">
        <stop offset="0%" stop-color="${light}" stop-opacity="0.72"/>
        <stop offset="100%" stop-color="${dark}" stop-opacity="0"/>
      </radialGradient>
    </defs>
    <rect width="300" height="170" fill="url(#${gid})"/>
    <rect width="300" height="170" fill="url(#${gid}_r)"/>
    <rect x="14" y="14" width="272" height="142" rx="8" fill="none" stroke="${light}" stroke-opacity="0.28" stroke-width="1"/>
    <text x="26" y="138" font-family="ui-sans-serif,system-ui,sans-serif" font-size="38" font-weight="800" fill="${light}" fill-opacity="0.24" letter-spacing="1">${String(t.code || '').replace(/[<>&]/g, '')}</text>
    <text x="274" y="34" text-anchor="end" font-family="ui-monospace,monospace" font-size="11" fill="${light}" fill-opacity="0.68">${ratio}</text>
  </svg>`
}
