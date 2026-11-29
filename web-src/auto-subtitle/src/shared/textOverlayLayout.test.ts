import { describe, expect, it } from 'vitest'
import { textBoxPixels, wrapTextLines } from './textOverlayLayout'

const width = (s: string) => s.length * 10

describe('text overlay layout', () => {
  it('wraps words onto new lines without exceeding the width', () => {
    expect(wrapTextLines('가 나 다 라', 35, width)).toEqual(['가 나', '다 라'])
  })
  it('splits a word that is wider than the whole line by character', () => {
    expect(wrapTextLines('abcdefgh', 30, width)).toEqual(['abc', 'def', 'gh'])
  })
  it('keeps explicit line breaks and an empty text as one empty line', () => {
    expect(wrapTextLines('one\ntwo', 100, width)).toEqual(['one', 'two'])
    expect(wrapTextLines('', 100, width)).toEqual([''])
  })
  it('caps the capsule box at 80% of the frame width and places it by percent', () => {
    const box = textBoxPixels({ sizePct: 5, x: 50, y: 10, boxStyle: 'capsule' }, 1920, 1080)
    expect(box.maxWidthPx).toBeCloseTo(1536)
    expect(box.centerX).toBeCloseTo(960)
    expect(box.bottomY).toBeCloseTo(972)
    expect(box.fontPx).toBeCloseTo(54)
    expect(box.radiusPx).toBe(Infinity)
  })
})
