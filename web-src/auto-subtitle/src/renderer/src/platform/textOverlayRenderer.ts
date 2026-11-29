import type { CompositionText } from '../../../shared/mediaComposition'
import { TEXT_BOX, textBoxPixels, wrapTextLines } from '../../../shared/textOverlayLayout'

/**
 * One full-frame transparent PNG for a text overlay piece, drawn with the same layout rules as the
 * preview. The font is the app font, so the export looks like the preview.
 */
export async function renderTextOverlayPng(item: CompositionText, width: number, height: number): Promise<Blob> {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('텍스트 이미지를 그릴 수 없습니다.')
  const box = textBoxPixels(item.style, width, height)
  const family = item.style.fontFamily
    ? `"${item.style.fontFamily}", ${getComputedStyle(document.body).fontFamily || 'sans-serif'}`
    : getComputedStyle(document.body).fontFamily || 'sans-serif'
  const weight = item.style.bold === false ? 400 : TEXT_BOX.weight
  ctx.font = `${item.style.italic ? 'italic ' : ''}${weight} ${box.fontPx}px ${family}`
  const lines = wrapTextLines(item.text, box.maxWidthPx - 2 * box.padX, s => ctx.measureText(s).width)
  const contentW = Math.max(...lines.map(l => ctx.measureText(l).width))
  const boxW = contentW + 2 * box.padX
  const boxH = lines.length * box.lineHeightPx + 2 * box.padY
  const left = box.centerX - boxW / 2
  const top = box.bottomY - boxH
  const alpha = Math.max(0, Math.min(1, item.style.bgOpacity / 100))
  const n = parseInt(item.style.bgColor.slice(1), 16)
  if (alpha > 0) {
    ctx.fillStyle = `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`
    roundRect(ctx, left, top, boxW, boxH, Math.min(box.radiusPx, boxH / 2))
    ctx.fill()
  }
  ctx.fillStyle = item.style.textColor
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.shadowColor = 'rgba(0,0,0,0.6)'
  ctx.shadowBlur = Math.max(1, box.fontPx * 0.12)
  const stroke = Math.max(0, Math.min(6, item.style.strokeWidth ?? 0)) * (height / 1080)
  if (stroke > 0) {
    ctx.strokeStyle = item.style.strokeColor ?? '#000000'
    ctx.lineWidth = stroke * 2
    ctx.lineJoin = 'round'
  }
  lines.forEach((line, i) => {
    const y = top + box.padY + (i + 0.5) * box.lineHeightPx
    if (stroke > 0) ctx.strokeText(line, box.centerX, y)
    ctx.fillText(line, box.centerX, y)
  })
  return new Promise<Blob>((resolve, reject) => canvas.toBlob(blob => (blob ? resolve(blob) : reject(new Error('텍스트 이미지 변환 실패'))), 'image/png'))
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}
