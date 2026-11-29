/**
 * Layout rules for text overlays that both the preview (CSS) and the export PNG (canvas) follow:
 * glyph size is a percent of the frame height, the box is padded in em, lines wrap so the box never
 * exceeds 80% of the frame width (10% clear on each side), and capsule boxes are fully rounded.
 */
export const TEXT_BOX = {
  lineHeight: 1.3,
  maxWidthRatio: 0.8,
  classic: { padX: 0.4, padY: 0.15, radiusEm: 0.2 },
  capsule: { padX: 0.9, padY: 0.25 },
  weight: 800
} as const

/**
 * Greedy word wrap. `measure` returns the rendered width of a string in the same unit as `maxWidth`.
 * A word wider than the line is split by character so nothing ever overflows the box.
 */
export function wrapTextLines(text: string, maxWidth: number, measure: (s: string) => number): string[] {
  const lines: string[] = []
  for (const paragraph of text.split(/\r?\n/)) {
    const words = paragraph.split(/\s+/).filter(Boolean)
    let line = ''
    const flush = () => { if (line) lines.push(line); line = '' }
    for (const word of words) {
      const candidate = line ? `${line} ${word}` : word
      if (measure(candidate) <= maxWidth) { line = candidate; continue }
      flush()
      let piece = ''
      for (const ch of word) {
        if (piece && measure(piece + ch) > maxWidth) { lines.push(piece); piece = ch } else piece += ch
      }
      line = piece
    }
    if (line) lines.push(line)
    else if (!paragraph.trim()) lines.push('')
  }
  return lines.length ? lines : ['']
}

/** Pixel box for an overlay in a frame of `frameW` x `frameH` (the export render size). */
export function textBoxPixels(style: { sizePct: number; x: number; y: number; boxStyle: 'classic' | 'capsule' },
  frameW: number, frameH: number) {
  const fontPx = Math.max(1, (style.sizePct / 100) * frameH)
  const pad = style.boxStyle === 'capsule' ? TEXT_BOX.capsule : TEXT_BOX.classic
  return {
    fontPx,
    padX: pad.padX * fontPx,
    padY: pad.padY * fontPx,
    lineHeightPx: TEXT_BOX.lineHeight * fontPx,
    maxWidthPx: TEXT_BOX.maxWidthRatio * frameW,
    centerX: (style.x / 100) * frameW,
    bottomY: frameH - (style.y / 100) * frameH,
    radiusPx: style.boxStyle === 'capsule' ? Infinity : TEXT_BOX.classic.radiusEm * fontPx
  }
}
