import { useEffect, useRef, useState, type ReactNode } from 'react'
import { TEXT_OVERLAY_STROKE_MAX, type TextOverlay, type TextOverlayStyle } from '../../../shared/mediaComposition'
import './TextFloatingMenu.css'

/** Palette in the order of the reference screenshot (black to light), plus the app's accent colors. */
const PALETTE = ['#000000', '#ffffff', '#7bd389', '#ffd54a', '#ff9f43', '#ff5b5b', '#ff4fa3', '#b06cff',
  '#2f7cff', '#2fc4ff', '#5f6b6e', '#cfd8dc']

type Popover = 'text' | 'stroke' | 'bg' | null

/**
 * Floating edit bar shown under a selected text on the preview (Canva-style): bold, italic, font,
 * size, text color, outline, background, shape. Every change goes through `onStyle`.
 */
export function TextFloatingMenu(props: {
  overlay: TextOverlay
  fonts: readonly string[]
  onStyle: (patch: Partial<TextOverlayStyle>) => void
  onRemove: () => void
}) {
  const { overlay, onStyle } = props
  const style = overlay.style
  const [popover, setPopover] = useState<Popover>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!popover) return
    const close = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setPopover(null)
    }
    document.addEventListener('pointerdown', close, true)
    return () => document.removeEventListener('pointerdown', close, true)
  }, [popover])
  const fontList = !style.fontFamily || props.fonts.includes(style.fontFamily)
    ? props.fonts : [style.fontFamily, ...props.fonts]

  return <div ref={rootRef} className="text-float-menu" role="toolbar" aria-label="텍스트 편집"
    onClick={e => e.stopPropagation()} onPointerDown={e => e.stopPropagation()}>
    {popover === 'text' ? <Swatches label="글자색" value={style.textColor} onChange={textColor => onStyle({ textColor })} /> : null}
    {popover === 'stroke' ? <Swatches label="테두리색" value={style.strokeColor ?? '#000000'} onChange={strokeColor => onStyle({ strokeColor })}>
      <label className="text-float-field">테두리 두께
        <input type="range" aria-label="테두리 두께" min={0} max={TEXT_OVERLAY_STROKE_MAX} step={0.5}
          value={style.strokeWidth ?? 0} onChange={e => onStyle({ strokeWidth: Number(e.target.value) })} />
        <span>{style.strokeWidth ?? 0}</span>
      </label>
    </Swatches> : null}
    {popover === 'bg' ? <Swatches label="배경색" value={style.bgColor} onChange={bgColor => onStyle({ bgColor })}>
      <label className="text-float-field">투명도
        <input type="range" aria-label="배경 투명도" min={0} max={100} step={1}
          value={style.bgOpacity} onChange={e => onStyle({ bgOpacity: Number(e.target.value) })} />
        <span>{style.bgOpacity}%</span>
      </label>
    </Swatches> : null}
    <div className="text-float-row">
      <ToggleButton label="굵게" pressed={style.bold !== false} onClick={() => onStyle({ bold: style.bold === false })}>
        <b>B</b>
      </ToggleButton>
      <ToggleButton label="기울임" pressed={!!style.italic} onClick={() => onStyle({ italic: !style.italic })}>
        <i>I</i>
      </ToggleButton>
      <select className="text-float-font" aria-label="글꼴" value={style.fontFamily ?? ''}
        onChange={e => onStyle({ fontFamily: e.target.value || undefined })}>
        <option value="">기본 글꼴</option>
        {fontList.map(font => <option key={font} value={font}>{font}</option>)}
      </select>
      <label className="text-float-size" title="글자 크기 (영상 높이의 %)">
        <span aria-hidden="true">Aa</span>
        <input type="number" aria-label="글자 크기" min={1} max={30} step={0.5} value={style.sizePct}
          onChange={e => { const n = Number(e.target.value); if (Number.isFinite(n) && n >= 1 && n <= 30) onStyle({ sizePct: n }) }} />
        <span>%</span>
      </label>
    </div>
    <div className="text-float-row">
      <ToggleButton label="글자색" pressed={popover === 'text'} onClick={() => setPopover(popover === 'text' ? null : 'text')}>
        <span className="text-float-glyph" style={{ borderBottomColor: style.textColor }}>A</span>
      </ToggleButton>
      <ToggleButton label="테두리" pressed={popover === 'stroke'} onClick={() => setPopover(popover === 'stroke' ? null : 'stroke')}>
        <span className="text-float-glyph text-float-glyph--outline">A</span>
      </ToggleButton>
      <ToggleButton label="배경" pressed={popover === 'bg'} onClick={() => setPopover(popover === 'bg' ? null : 'bg')}>
        <span className="text-float-bg" style={{ background: style.bgColor }} />
      </ToggleButton>
      <span className="text-float-sep" aria-hidden="true" />
      <ToggleButton label="기본 모양" pressed={style.boxStyle === 'classic'} onClick={() => onStyle({ boxStyle: 'classic' })}>
        <span className="text-float-shape">▭</span>
      </ToggleButton>
      <ToggleButton label="캡슐 모양" pressed={style.boxStyle === 'capsule'} onClick={() => onStyle({ boxStyle: 'capsule' })}>
        <span className="text-float-shape">⬭</span>
      </ToggleButton>
      <span className="text-float-sep" aria-hidden="true" />
      <button type="button" className="text-float-delete" onClick={props.onRemove}>삭제</button>
    </div>
  </div>
}

function ToggleButton(props: { label: string; pressed: boolean; onClick: () => void; children: ReactNode }) {
  return <button type="button" className="text-float-btn" aria-label={props.label} aria-pressed={props.pressed}
    title={props.label} onClick={props.onClick}>{props.children}</button>
}

/** Color grid popover with a custom picker; `children` adds extra controls below the grid. */
function Swatches(props: { label: string; value: string; onChange: (value: string) => void; children?: ReactNode }) {
  return <div className="text-float-popover" role="dialog" aria-label={props.label}>
    <div className="text-float-swatches" role="group" aria-label={`${props.label} 팔레트`}>
      {PALETTE.map(color => <button key={color} type="button" style={{ background: color }} title={color}
        aria-label={`${props.label} ${color}`} aria-pressed={props.value.toLowerCase() === color}
        onClick={() => props.onChange(color)} />)}
      <label className="text-float-custom" title="직접 지정">
        <span aria-hidden="true">+</span>
        <input type="color" aria-label={`${props.label} 직접 지정`} value={props.value} onChange={e => props.onChange(e.target.value)} />
      </label>
    </div>
    {props.children}
  </div>
}
