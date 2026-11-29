import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from 'react'
import { type InsertionGroup, type MediaAsset, type MediaFit, type TextOverlay, type TextOverlayStyle } from '../../../shared/mediaComposition'
import { TextFloatingMenu } from './TextFloatingMenu'
import { useAssetUrl } from '../platform/assetUrl'
import './mediaClips.css'

/**
 * Inserted clips playing (or parked) in the preview. The original video and its WebAudio sound are
 * stopped for the whole session; `offset` is seconds into the group where this session started.
 */
export type InsertSession = { seq: number; group: InsertionGroup; offset: number; playing: boolean }

export type PreviewOverlay = { id: string; assetId: string; start: number; end: number; fit: MediaFit }
export type PreviewText = { id: string; text: string; start: number; end: number; style: TextOverlayStyle }

type Box = { left: number; top: number; width: number; height: number }

type Props = {
  assets: readonly MediaAsset[]
  readyAssets: ReadonlySet<string>
  overlays: readonly PreviewOverlay[]
  /** Text overlays in original time; shown with the same visibility rule as image overlays. */
  texts?: readonly PreviewText[]
  /** Text overlay selected by clicking it on the preview (shows the floating edit menu). */
  selectedText?: TextOverlay | null
  onSelectText?: (id: string | null) => void
  fonts?: readonly string[]
  onTextStyle?: (id: string, patch: Partial<TextOverlayStyle>) => void
  onTextRemove?: (id: string) => void
  session: InsertSession | null
  volume: number
  /** The video frame inside the preview stack; overlays and inserted clips cover exactly this box. */
  box: Box
  /** The App calls the registered function with the original time on every playhead update. */
  registerOverlayUpdate: (update: ((sourceSec: number) => void) | null) => void
  onInsertTime: (groupOffset: number) => void
  onInsertEnd: () => void
}

const boxStyle = (box: Box): CSSProperties => box.width > 0 && box.height > 0
  ? { left: box.left, top: box.top, width: box.width, height: box.height }
  : { left: 0, top: 0, width: '100%', height: '100%' }

export function MediaPreviewLayer(props: Props) {
  const { assets, readyAssets, overlays, session, registerOverlayUpdate } = props
  /** Text being dragged on the preview: its position follows the pointer until release (one undo step). */
  const [drag, setDrag] = useState<{ id: string; x: number; y: number } | null>(null)
  const startTextDrag = (id: string, event: ReactPointerEvent<HTMLElement>) => {
    if (event.button !== 0) return
    event.stopPropagation()
    const frame = props.box
    const target = texts.find(t => t.id === id)
    if (!target || frame.width <= 0 || frame.height <= 0) return
    const startX = event.clientX, startY = event.clientY
    const origin = { x: target.style.x, y: target.style.y }
    let last = origin
    let moved = false
    // The whole text box stays inside the frame: x is its center, y its bottom edge (both in % of the frame).
    const el = event.currentTarget as HTMLElement
    const w = el.offsetWidth, h = el.offsetHeight
    const fit = (n: number, lo: number, hi: number) => Math.round(Math.max(lo, Math.min(hi, n)) * 10) / 10
    const clampX = (n: number) => fit(n, (w / 2 / frame.width) * 100, 100 - (w / 2 / frame.width) * 100)
    const clampY = (n: number) => fit(n, 0, 100 - (h / frame.height) * 100)
    const move = (ev: PointerEvent) => {
      const dx = ev.clientX - startX, dy = ev.clientY - startY
      if (!moved && Math.hypot(dx, dy) < 3) return
      moved = true
      last = { x: clampX(origin.x + (dx / frame.width) * 100), y: clampY(origin.y - (dy / frame.height) * 100) }
      setDrag({ id, ...last })
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
      setDrag(null)
      if (moved && (last.x !== origin.x || last.y !== origin.y)) props.onTextStyle?.(id, { x: last.x, y: last.y })
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
  }
  const texts = props.texts ?? []
  const assetsById = useMemo(() => new Map(assets.map(a => [a.id, a])), [assets])
  const overlayRootRef = useRef<HTMLDivElement>(null)
  const overlaysRef = useRef(overlays)
  overlaysRef.current = overlays
  const textsRef = useRef(texts)
  textsRef.current = texts
  const sessionRef = useRef(session)
  sessionRef.current = session
  const lastSourceRef = useRef(0)

  // Overlays are shown and hidden imperatively on every playhead update (no React render per frame).
  useEffect(() => {
    const update = (sourceSec: number) => {
      lastSourceRef.current = sourceSec
      const root = overlayRootRef.current
      if (!root) return
      const hidden = sessionRef.current !== null
      for (const el of Array.from(root.children) as HTMLElement[]) {
        const o = findRange(el.dataset.overlayId, overlaysRef.current, textsRef.current)
        el.style.visibility = !hidden && o && sourceSec >= o.start - 1e-6 && sourceSec < o.end ? 'visible' : 'hidden'
      }
    }
    registerOverlayUpdate(update)
    return () => registerOverlayUpdate(null)
  }, [registerOverlayUpdate])
  useLayoutEffect(() => {
    const root = overlayRootRef.current
    if (!root) return
    const hidden = session !== null
    const t = lastSourceRef.current
    for (const el of Array.from(root.children) as HTMLElement[]) {
      const o = findRange(el.dataset.overlayId, overlays, texts)
      el.style.visibility = !hidden && o && t >= o.start - 1e-6 && t < o.end ? 'visible' : 'hidden'
    }
  })

  return <>
    <div ref={overlayRootRef} className="media-overlay-layer" style={boxStyle(props.box)} aria-hidden="true">
      {overlays.map(o => <OverlayImage key={o.id} id={o.id} asset={assetsById.get(o.assetId)}
        ready={readyAssets.has(o.assetId)} fit={o.fit} />)}
      {texts.map(t => <OverlayText key={t.id} id={t.id} text={t.text} style={t.style} box={props.box}
        pos={drag?.id === t.id ? drag : undefined} onSelect={props.onSelectText} onDragStart={startTextDrag} />)}
    </div>
    {props.selectedText ? <TextMenuLayer box={props.box} fonts={props.fonts ?? []}
      text={drag?.id === props.selectedText.id ? { ...props.selectedText, style: { ...props.selectedText.style, x: drag.x, y: drag.y } } : props.selectedText}
      onStyle={patch => props.onTextStyle?.(props.selectedText!.id, patch)}
      onRemove={() => props.onTextRemove?.(props.selectedText!.id)}
      onClose={() => props.onSelectText?.(null)} /> : null}
    {session ? <InsertPlayer key={session.seq} session={session} assetsById={assetsById} readyAssets={readyAssets}
      volume={props.volume} box={props.box} onTime={props.onInsertTime} onEnd={props.onInsertEnd} /> : null}
  </>
}

function findRange(id: string | undefined, images: readonly { id: string; start: number; end: number }[],
  texts: readonly { id: string; start: number; end: number }[]) {
  return images.find(item => item.id === id) ?? texts.find(item => item.id === id)
}

/** Text over the frame: size and position are percentages of the frame, so it matches export. */
export function textOverlayCss(style: TextOverlayStyle, box: Box): CSSProperties {
  const capsule = style.boxStyle === 'capsule'
  const alpha = Math.max(0, Math.min(1, style.bgOpacity / 100))
  const bg = hexToRgba(style.bgColor, alpha)
  const scale = (box.height > 0 ? box.height : 1000) / 1080
  const stroke = Math.max(0, Math.min(6, style.strokeWidth ?? 0)) * scale
  const strokeColor = style.strokeColor ?? '#000000'
  return {
    position: 'absolute',
    left: `${style.x}%`,
    bottom: `${style.y}%`,
    transform: 'translateX(-50%)',
    pointerEvents: 'auto',
    cursor: 'pointer',
    fontSize: `${Math.max(1, (style.sizePct / 100) * (box.height > 0 ? box.height : 1000))}px`,
    lineHeight: 1.3,
    fontWeight: style.bold === false ? 400 : 800,
    fontStyle: style.italic ? 'italic' : 'normal',
    fontFamily: style.fontFamily ? `"${style.fontFamily}", inherit` : undefined,
    color: style.textColor,
    background: bg,
    padding: capsule ? '0.25em 0.9em' : '0.15em 0.4em',
    borderRadius: capsule ? '999px' : '0.2em',
    maxWidth: `${Math.round(CAPSULE_MAX_RATIO * 100)}%`,
    width: 'max-content',
    whiteSpace: 'normal',
    overflowWrap: 'break-word',
    textAlign: 'center',
    textShadow: stroke > 0
      ? [`-${stroke}px 0 ${strokeColor}`, `0 ${stroke}px ${strokeColor}`, `${stroke}px 0 ${strokeColor}`, `0 -${stroke}px ${strokeColor}`, '0 0 0.12em rgba(0,0,0,0.6)'].join(', ')
      : '0 0 0.12em rgba(0,0,0,0.6)'
  }
}
const CAPSULE_MAX_RATIO = 0.8

function hexToRgba(hex: string, alpha: number): string {
  const n = parseInt(hex.slice(1), 16)
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`
}

function OverlayText(props: { id: string; text: string; style: TextOverlayStyle; box: Box; pos?: { x: number; y: number };
  onSelect?: (id: string) => void; onDragStart: (id: string, event: ReactPointerEvent<HTMLElement>) => void }) {
  const style = props.pos ? { ...props.style, x: props.pos.x, y: props.pos.y } : props.style
  return <div className="media-overlay-item media-overlay-text" data-overlay-id={props.id} style={{ visibility: 'hidden' }}>
    <div className="media-overlay-text-box" style={textOverlayCss(style, props.box)}
      onClick={e => { e.stopPropagation(); props.onSelect?.(props.id) }}
      onPointerDown={e => props.onDragStart(props.id, e)}>{props.text}</div>
  </div>
}

/** Floating menu under the selected text; closes on a click anywhere outside the text and the menu. */
function TextMenuLayer(props: { text: TextOverlay; box: Box; fonts: readonly string[]; onStyle: (patch: Partial<TextOverlayStyle>) => void;
  onRemove: () => void; onClose: () => void }) {
  useEffect(() => {
    const close = (event: PointerEvent) => {
      const target = event.target as Element | null
      if (target?.closest('.text-float-menu, .media-overlay-text-box')) return
      props.onClose()
    }
    document.addEventListener('pointerdown', close, true)
    return () => document.removeEventListener('pointerdown', close, true)
  }, [props.onClose]) // eslint-disable-line react-hooks/exhaustive-deps
  const layerRef = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ menuW: 0, menuH: 0, textH: 0 })
  const textId = props.text.id
  const measure = () => {
    const menu = menuRef.current
    if (!menu) return
    const textEl = document.querySelector<HTMLElement>(`[data-overlay-id="${textId}"] .media-overlay-text-box`)
    const next = { menuW: menu.offsetWidth, menuH: menu.offsetHeight, textH: textEl?.offsetHeight ?? 0 }
    setSize(prev => (prev.menuW === next.menuW && prev.menuH === next.menuH && prev.textH === next.textH ? prev : next))
  }
  const measureRef = useRef(measure)
  measureRef.current = measure
  // After every render (text moved, style changed) and whenever the menu itself resizes (a color popover opens).
  useLayoutEffect(() => { measureRef.current() })
  useEffect(() => {
    const menu = menuRef.current
    if (!menu || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => measureRef.current())
    observer.observe(menu)
    return () => observer.disconnect()
  }, [])
  const W = props.box.width, H = props.box.height
  const { x, y } = props.text.style
  const gap = 10, margin = 8
  const bottomEdge = H - (y / 100) * H
  const centerX = (x / 100) * W
  const left = Math.max(margin, Math.min(centerX - size.menuW / 2, W - size.menuW - margin))
  let top = bottomEdge + gap
  if (top + size.menuH > H - margin) top = bottomEdge - size.textH - gap - size.menuH
  top = Math.max(margin, Math.min(top, H - size.menuH - margin))
  return <div ref={layerRef} className="text-menu-layer" style={boxStyle(props.box)}>
    <div ref={menuRef} className="text-menu-anchor" style={{ left, top }}>
      <TextFloatingMenu overlay={props.text} fonts={props.fonts} onStyle={props.onStyle} onRemove={props.onRemove} />
    </div>
  </div>
}

function OverlayImage(props: { id: string; asset: MediaAsset | undefined; ready: boolean; fit: MediaFit }) {
  const url = useAssetUrl(props.asset?.path, props.ready)
  return <div className="media-overlay-item" data-overlay-id={props.id} style={{ visibility: 'hidden' }}>
    {url ? <img src={url} alt="" draggable={false} style={{ objectFit: props.fit }} /> : null}
  </div>
}

type PlayerProps = {
  session: InsertSession
  assetsById: ReadonlyMap<string, MediaAsset>
  readyAssets: ReadonlySet<string>
  volume: number
  box: Box
  onTime: (offset: number) => void
  onEnd: () => void
}

function InsertPlayer({ session, assetsById, readyAssets, volume, box, onTime, onEnd }: PlayerProps) {
  const { group } = session
  const starts = useMemo(() => {
    let acc = 0
    return group.clips.map(c => { const s = acc; acc += c.duration; return s })
  }, [group])
  const indexAt = (offset: number) => {
    for (let i = group.clips.length - 1; i >= 0; i--) if (offset >= starts[i]! - 1e-6) return i
    return 0
  }
  const [index, setIndex] = useState(() => indexAt(session.offset))
  /**
   * Until the clip's first frame is on screen the layer stays see-through, so the original's held frame
   * shows instead of a black flash; after that it is opaque (black bars around a contained clip).
   */
  const [shown, setShown] = useState(false)
  const indexRef = useRef(index)
  const offsetRef = useRef(session.offset)
  const readyRef = useRef(false)
  const doneRef = useRef(false)
  const videoRef = useRef<HTMLVideoElement>(null)
  const callbacks = useRef({ onTime, onEnd })
  callbacks.current = { onTime, onEnd }

  const clip = group.clips[index]!
  const asset = assetsById.get(clip.assetId)
  const url = useAssetUrl(asset?.path, readyAssets.has(clip.assetId))
  const isVideo = clip.kind === 'video'
  /** Without a playable file the clip still lasts its length (black, silent) so playback never stalls. */
  const timerClock = !isVideo || !url
  const timerClockRef = useRef(timerClock)
  timerClockRef.current = timerClock

  // Entering a clip: images (and missing files) are ready at once; a video first seeks to its in-point.
  useEffect(() => {
    readyRef.current = timerClock
    const video = videoRef.current
    if (timerClock || !video) return
    const local = Math.max(0, offsetRef.current - starts[index]!)
    const target = (clip.kind === 'video' ? clip.sourceStart : 0) + Math.min(local, clip.duration)
    const markReady = () => {
      readyRef.current = true
      setShown(true)
      if (session.playing && !doneRef.current) void video.play().catch(() => undefined)
    }
    const onLoaded = () => {
      if (Math.abs(video.currentTime - target) < 0.02) markReady()
      else video.currentTime = target
    }
    video.addEventListener('seeked', markReady)
    video.addEventListener('loadeddata', onLoaded)
    if (video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) onLoaded()
    return () => {
      video.removeEventListener('seeked', markReady)
      video.removeEventListener('loadeddata', onLoaded)
      video.pause()
    }
  }, [index, url, timerClock]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const video = videoRef.current
    if (!video) return
    video.volume = Math.max(0, Math.min(1, volume))
    video.muted = clip.kind === 'video' ? clip.muted : true
  }, [volume, clip, url])

  // The clock: video time for a playing video clip, wall time for images and missing files.
  useEffect(() => {
    callbacks.current.onTime(offsetRef.current)
    if (!session.playing) {
      videoRef.current?.pause()
      return
    }
    let frame = 0
    let last = performance.now()
    const tick = (now: number) => {
      const dt = Math.max(0, (now - last) / 1000)
      last = now
      const i = indexRef.current
      const c = group.clips[i]!
      if (readyRef.current && !doneRef.current) {
        const video = videoRef.current
        if (c.kind === 'video' && video && !timerClockRef.current) {
          offsetRef.current = Math.max(offsetRef.current, starts[i]! + (video.currentTime - c.sourceStart))
        } else {
          offsetRef.current += dt
        }
        if (offsetRef.current >= starts[i]! + c.duration - 1e-3) {
          if (i + 1 < group.clips.length) {
            videoRef.current?.pause()
            offsetRef.current = starts[i + 1]!
            indexRef.current = i + 1
            readyRef.current = false
            setIndex(i + 1)
          } else {
            doneRef.current = true
            videoRef.current?.pause()
            offsetRef.current = group.duration
            callbacks.current.onTime(group.duration)
            callbacks.current.onEnd()
            return
          }
        }
        callbacks.current.onTime(offsetRef.current)
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [session.playing, group, starts])

  const fit = { objectFit: clip.fit } as const
  // A missing file never loads: show the black frame with its message after a moment.
  useEffect(() => {
    if (url) return
    const timer = window.setTimeout(() => setShown(true), 300)
    return () => window.clearTimeout(timer)
  }, [url])

  return <div className={`media-insert-layer${shown ? ' is-shown' : ''}`} style={boxStyle(box)} aria-label={`삽입 ${clip.kind === 'image' ? '이미지' : '영상'}: ${asset?.name ?? ''}`}>
    {url ? (isVideo
      ? <video key={clip.id} ref={videoRef} src={url} playsInline preload="auto" style={fit} />
      : <img key={clip.id} src={url} alt="" draggable={false} style={fit} onLoad={() => setShown(true)}
        ref={img => { if (img?.complete && img.naturalWidth > 0) setShown(true) }} />)
      : <span className="media-insert-missing">{asset ? '파일을 불러오는 중이거나 찾을 수 없습니다' : '파일 정보 없음'}</span>}
  </div>
}
