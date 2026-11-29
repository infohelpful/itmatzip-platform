import { describe, expect, it } from 'vitest'
import {
  buildMediaComposition, parseMediaEdits, textOverlaySourceRanges, DEFAULT_TEXT_OVERLAY_STYLE,
  type MediaEdits, type TextOverlay
} from './mediaComposition'
import type { SubtitleLine } from './subtitles'

const lines = (): SubtitleLine[] => [{
  start: 0, end: 4, text: 'ab',
  words: [
    { id: 'w1', start: 0, end: 1, word: 'a' },
    { id: 'w2', start: 2, end: 3, word: 'b' }
  ]
} as SubtitleLine]

const text = (over: Partial<TextOverlay> = {}): TextOverlay => ({
  id: 't1', text: '제목',
  start: { sourceTime: 0, wordId: 'w1', edge: 'start' },
  end: { sourceTime: 3, wordId: 'w2', edge: 'end' },
  style: { ...DEFAULT_TEXT_OVERLAY_STYLE },
  ...over
})

const edits = (texts: TextOverlay[]): MediaEdits => ({ version: 1, assets: [], insertions: [], overlays: [], texts })

describe('text overlays', () => {
  it('resolves word-anchored ranges and follows word timing edits', () => {
    const subs = lines()
    expect(textOverlaySourceRanges(edits([text()]), subs, 10)).toMatchObject([{ start: 0, end: 3 }])
    subs[0]!.words![1]!.end = 3.5
    expect(textOverlaySourceRanges(edits([text()]), subs, 10)).toMatchObject([{ start: 0, end: 3.5 }])
  })

  it('keeps a single-word attachment when both edges point at the same word', () => {
    const one = text({ start: { sourceTime: 2, wordId: 'w2', edge: 'start' }, end: { sourceTime: 3, wordId: 'w2', edge: 'end' } })
    expect(textOverlaySourceRanges(edits([one]), lines(), 10)).toMatchObject([{ start: 2, end: 3 }])
  })

  it('round-trips through parse and rejects out-of-range style values', () => {
    const parsed = parseMediaEdits(JSON.parse(JSON.stringify(edits([text()]))))
    expect(parsed.texts).toHaveLength(1)
    expect(() => parseMediaEdits(edits([text({ style: { ...DEFAULT_TEXT_OVERLAY_STYLE, sizePct: 99 } })]))).toThrow()
    expect(() => parseMediaEdits(edits([text({ text: '   ' })]))).toThrow()
  })

  it('keeps font, stroke, bold and italic through parse and rejects bad stroke width', () => {
    const styled = text({ style: { ...DEFAULT_TEXT_OVERLAY_STYLE, fontFamily: 'Pretendard', strokeColor: '#112233',
      strokeWidth: 2, bold: false, italic: true } })
    const parsed = parseMediaEdits(JSON.parse(JSON.stringify(edits([styled])))).texts![0]!.style
    expect(parsed).toMatchObject({ fontFamily: 'Pretendard', strokeColor: '#112233', strokeWidth: 2, bold: false, italic: true })
    expect(() => parseMediaEdits(edits([text({ style: { ...DEFAULT_TEXT_OVERLAY_STYLE, strokeWidth: 9 } })]))).toThrow()
  })

  it('reads older files without a texts field', () => {
    const old = { version: 1, assets: [], insertions: [], overlays: [] }
    expect(parseMediaEdits(old).texts).toBeUndefined()
  })

  it('places text in finished-video time when the original is cut', () => {
    const plan = buildMediaComposition(10, [{ start: 0, end: 1 }], lines(), edits([text()]))
    expect(plan.texts).toEqual([expect.objectContaining({ start: 0, end: 2 })])
  })
})
