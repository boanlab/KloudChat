import { ChevronLeft, ChevronRight, Maximize, Presentation, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal, flushSync } from 'react-dom'
import { artifactsApi } from '@/lib/api'
import { FRAMES, drawIntoFitting, frameElement, paperStyles, rasterise, slideTheme } from '@/lib/mermaid'
import { cn } from '@/lib/utils'
import type { Slide } from '@/types'
import { useStore } from '@/store/useStore'
import { SlideChart } from '@/components/slides/SlideChart'
import { PatternView } from '@/components/slides/PatternView'
import { patternOf } from '@/components/slides/patterns'
import { BODY_BOTTOM, BODY_TOP, BULLET_GAP, FLOOR_PT, LEADING, PAD_X, TYPE, columnShares, lines, sharedValue, tablePad, tableSize, titlePt, units } from '@/components/slides/typeScale'
import { useT } from '@/lib/useT'
import { fontFamilyFor } from '@/components/report/docType'
import { PAIRED, pairedLayout } from '@/components/slides/relayout'

/** Whether a slide has content in any field; mirrors `deck.has_content` on the server. */
function hasContent(slide: Slide): boolean {
  if (STRUCTURAL.includes(slide.layout)) return true
  return Boolean(
    slide.bullets?.length ||
      slide.body?.trim() ||
      slide.rows?.length ||
      slide.metrics?.length ||
      slide.chart ||
      slide.bands?.length ||
      slide.tiles?.length ||
      slide.timeline?.length ||
      slide.steps?.length ||
      slide.cards?.length ||
      slide.items?.length ||
      slide.columns?.length ||
      slide.diagram?.source,
  )
}

/** 「01. 시장 구조」 → 「시장 구조」: a divider and the agenda print the number themselves. */
function unnumbered(title: string): string {
  return title.replace(/^\s*(?:\d{1,2}|[IVX]{1,4})\s?[.)．:]\s*/, '').trim() || title
}

/** A picture's caption, or '' when it only repeats the slide's title (as `deck_export`). */
function captionOf(slide: Slide): string {
  const caption = slide.image?.caption || slide.diagram?.caption || ''
  // a figure alone on its slide: the title names it
  if (slide.diagram && !hasWords(slide)) return ''
  const words = (text: string) => text.match(/[가-힣A-Za-z]+/g) ?? []
  const said = words(caption)
  const title = words(slide.title || '').join('')
  if (!said.length || !title) return said.length ? caption : ''
  // every word in the title (「공사 단계」 under 「공사 4단계」), or the title in the caption
  return said.every((word) => title.includes(word)) || said.join('').includes(title) ? '' : caption
}

/** Whether a slide says anything besides its title and picture. */
function hasWords(slide: Slide): boolean {
  return Boolean(
    slide.bullets?.length ||
      slide.body?.trim() ||
      slide.rows?.length ||
      slide.metrics?.length ||
      slide.chart ||
      slide.bands?.length ||
      slide.tiles?.length ||
      slide.timeline?.length ||
      slide.steps?.length ||
      slide.cards?.length ||
      slide.items?.length ||
      slide.columns?.length,
  )
}

/** Layouts that count as content without a body: cover, dividers, agenda. */
const STRUCTURAL: Slide['layout'][] = ['title', 'section', 'agenda']
/** Layouts drawn as a cover. */
const COVERS: Slide['layout'][] = ['title', 'section', 'closing']

// Korean line breaking, inherited from each slide root; `_deck/seed.html` matches.
const KOREAN_WRAP = { wordBreak: 'keep-all', overflowWrap: 'break-word' } as const
/** Titles wrap with even lines, so the last line is never one stranded word. */
const BALANCED = { ...KOREAN_WRAP, textWrap: 'balance' } as const

type VisualStyle = 'editorial' | 'poster' | 'minimal' | 'dark' | 'split' | 'warm' | 'mono' | 'pastel' | 'forest' | 'slate' | 'paper'

/** Visual style parameters; `deck_export` keeps an identical table. */
interface Look {
  bg: string
  ink: string
  muted: string
  faint: string
  hair: string
  /** Accent percentage in the tint. */
  tint: number
  card: 'filled' | 'outlined'
  radius: number
  badge: 'square' | 'circle'
  cover: 'gradient' | 'wash' | 'glow' | 'split' | 'paper' | 'brackets'
  ornament: 'top-band' | 'left-bar' | 'corner-circle' | 'bottom-rule' | 'gutter' | 'frame' | 'bottom-band'
  /** Title weight, title letter-spacing in slide units, and body line height; `deck_export` reads `leading`. */
  titleWeight: number
  tracking: number
  leading: number
}

const LOOKS: Record<VisualStyle, Look> = {
  editorial: { bg: '#ffffff', ink: '#1a1a1a', muted: '#666666', faint: '#757575', hair: '#e6e6e6', tint: 7, card: 'filled', radius: 0, badge: 'square', cover: 'gradient', ornament: 'top-band', titleWeight: 700, tracking: -0.2, leading: 1.6 },
  poster: { bg: '#f7f3ed', ink: '#1a1a1a', muted: '#666666', faint: '#6d6d6d', hair: '#e2ddd4', tint: 9, card: 'filled', radius: 0, badge: 'square', cover: 'gradient', ornament: 'left-bar', titleWeight: 800, tracking: -0.4, leading: 1.55 },
  minimal: { bg: '#ffffff', ink: '#1a1a1a', muted: '#666666', faint: '#757575', hair: '#ececec', tint: 5, card: 'outlined', radius: 0, badge: 'square', cover: 'wash', ornament: 'corner-circle', titleWeight: 600, tracking: -0.3, leading: 1.7 },
  dark: { bg: '#0f172a', ink: '#f1f5f9', muted: '#a3b1c6', faint: '#8a99ae', hair: '#273449', tint: 22, card: 'filled', radius: 6, badge: 'circle', cover: 'glow', ornament: 'bottom-rule', titleWeight: 700, tracking: 0, leading: 1.6 },
  split: { bg: '#ffffff', ink: '#111827', muted: '#5b6472', faint: '#6d757f', hair: '#e5e7eb', tint: 6, card: 'outlined', radius: 0, badge: 'square', cover: 'split', ornament: 'gutter', titleWeight: 700, tracking: -0.2, leading: 1.6 },
  warm: { bg: '#f6f1e8', ink: '#3f3328', muted: '#7a6a5a', faint: '#74695e', hair: '#e2d8c8', tint: 12, card: 'filled', radius: 10, badge: 'circle', cover: 'paper', ornament: 'bottom-band', titleWeight: 700, tracking: 0, leading: 1.7 },
  mono: { bg: '#ffffff', ink: '#111111', muted: '#555555', faint: '#757575', hair: '#111111', tint: 0, card: 'outlined', radius: 0, badge: 'square', cover: 'brackets', ornament: 'frame', titleWeight: 700, tracking: 0.3, leading: 1.6 },
  pastel: { bg: '#f3f0fa', ink: '#2b2540', muted: '#6b6480', faint: '#6d687b', hair: '#e3ddf0', tint: 14, card: 'filled', radius: 12, badge: 'circle', cover: 'wash', ornament: 'corner-circle', titleWeight: 600, tracking: -0.2, leading: 1.65 },
  forest: { bg: '#f1f5f0', ink: '#1f2d22', muted: '#5c6b5e', faint: '#646d65', hair: '#d9e2da', tint: 10, card: 'filled', radius: 6, badge: 'square', cover: 'gradient', ornament: 'left-bar', titleWeight: 700, tracking: -0.2, leading: 1.6 },
  slate: { bg: '#eef1f5', ink: '#1c2431', muted: '#55617a', faint: '#616a7a', hair: '#d5dbe6', tint: 8, card: 'outlined', radius: 2, badge: 'square', cover: 'split', ornament: 'bottom-rule', titleWeight: 700, tracking: 0, leading: 1.6 },
  paper: { bg: '#fbfaf6', ink: '#2a2622', muted: '#6b655c', faint: '#767169', hair: '#e6e1d6', tint: 6, card: 'outlined', radius: 0, badge: 'square', cover: 'paper', ornament: 'frame', titleWeight: 600, tracking: 0, leading: 1.7 },
}
type SlideElement = 'title' | 'content' | 'image' | 'table' | 'chart' | 'metrics' | 'cards'

/** Keep only the inline markup the toolbar can create. */
function cleanInlineHtml(html: string): string {
  const document = new DOMParser().parseFromString(`<div>${html}</div>`, 'text/html')
  const root = document.body.firstElementChild as HTMLElement
  const allowed = new Set(['B', 'STRONG', 'I', 'EM', 'U', 'SPAN', 'FONT', 'BR'])
  const clean = (node: Node): Node | null => {
    if (node.nodeType === Node.TEXT_NODE) return document.createTextNode(node.textContent ?? '')
    if (!(node instanceof HTMLElement)) return null
    if (!allowed.has(node.tagName)) {
      const fragment = document.createDocumentFragment()
      Array.from(node.childNodes).forEach((child) => { const next = clean(child); if (next) fragment.append(next) })
      return fragment
    }
    // `execCommand(fontSize)` emits `<font size>`; converted to a relative size that scales with the slide.
    const element = document.createElement(node.tagName === 'FONT' ? 'span' : node.tagName.toLowerCase())
    if (node.tagName === 'FONT') {
      const size = node.getAttribute('size')
      const color = node.getAttribute('color')
      const relative: Record<string, string> = { '1': '0.65em', '2': '0.8em', '3': '1em', '4': '1.15em', '5': '1.35em', '6': '1.65em', '7': '2em' }
      const styles: string[] = []
      if (size && relative[size]) styles.push(`font-size:${relative[size]}`)
      if (color && /^(#[0-9a-f]{3,8}|rgb\([\d ,.]+\))$/i.test(color)) styles.push(`color:${color}`)
      if (styles.length) element.setAttribute('style', styles.join(';'))
    }
    if (node.tagName === 'SPAN') {
      const safe = ['font-size', 'font-weight', 'font-style', 'text-decoration', 'color']
        .map((name) => [name, node.style.getPropertyValue(name)] as const)
        .filter(([, value]) => value && !/[();]|url/i.test(value))
      if (safe.length) element.setAttribute('style', safe.map(([name, value]) => `${name}:${value}`).join(';'))
    }
    Array.from(node.childNodes).forEach((child) => { const next = clean(child); if (next) element.append(next) })
    return element
  }
  const output = document.createElement('div')
  Array.from(root.childNodes).forEach((child) => { const next = clean(child); if (next) output.append(next) })
  return output.innerHTML
}

function inlineText(html: string): string {
  return new DOMParser().parseFromString(html, 'text/html').body.textContent ?? ''
}

/** One slide in a 400x225 unit space, scaled; geometry matches `deck_export.py`. Also draws gallery thumbnails. */
export function SlideView({
  slide,
  scale = 1,
  writing = true,
  deckTitle = '',
  brand,
  index,
  total,
  editable = false,
  onEdit,
  selectedElement,
  onSelectElement,
  onOverflow,
  artifactId,
}: {
  slide: Slide
  scale?: number
  /** Whether the deck is still being written; decides what an empty slide says. */
  writing?: boolean
  /** Footer fields; omitted for thumbnails. */
  deckTitle?: string
  index?: number
  total?: number
  /** Deck-level design: accent, footer line, logo, visual style. */
  brand?: { accent?: string; footer?: string; logo?: string; visualStyle?: VisualStyle; font?: 'gothic' | 'serif' | string }
  /** Makes the text `contentEditable`; edits come back through `onEdit` as a whole slide. */
  editable?: boolean
  onEdit?: (next: Slide) => void
  selectedElement?: SlideElement | null
  onSelectElement?: (element: SlideElement) => void
  onOverflow?: (overflowing: boolean) => void
  /** Set on the editor's stage only: the browser stores its raster of a slide's own figure onto this deck. */
  artifactId?: string
}) {
  const t = useT()
  // The slide as typed; a ref so re-renders do not move the caret.
  const working = useRef(slide)
  const canvas = useRef<HTMLDivElement>(null)
  // Every edit reaches the parent via `onEdit`, so an unseen slide object is newer than the copy.
  const seen = useRef(slide)
  if (!editable || slide !== seen.current) {
    working.current = slide
    seen.current = slide
  }
  const edit = (patch: Partial<Slide>) => {
    working.current = { ...working.current, ...patch }
    onEdit?.(working.current)
  }
  const selectable = (element: SlideElement) => editable
    ? ({
        onPointerDown: (event: React.PointerEvent<HTMLElement>) => {
          event.stopPropagation()
          onSelectElement?.(element)
        },
        'data-slide-element': element,
        'data-selected': selectedElement === element ? 'true' : undefined,
      } as const)
    : {}
  // The bullet an Enter just split: its blur must not write the unsplit text back.
  const splitBullet = useRef<string | null>(null)
  const typed = (key: string, read: (text: string) => Partial<Slide>) =>
    editable
      ? ({
          contentEditable: true,
          suppressContentEditableWarning: true,
          spellCheck: false,
          onBlur: (e: React.FocusEvent<HTMLElement>) => {
            if (splitBullet.current === key) {
              splitBullet.current = null
              return
            }
            const html = cleanInlineHtml(e.currentTarget.innerHTML)
            const richText = { ...(working.current.richText ?? {}) }
            if (html === (e.currentTarget.textContent ?? '')) delete richText[key]
            else richText[key] = html
            edit({ ...read(e.currentTarget.textContent ?? ''), richText: Object.keys(richText).length ? richText : undefined })
          },
          className: 'outline-none focus:bg-accent-soft/40',
        } as const)
      : {}
  // One bullet per line: Enter splits into a new bullet, Backspace on an empty one removes it
  const bulletKeys = (i: number) =>
    editable
      ? ({
          'data-bullet': i,
          onKeyDown: (e: React.KeyboardEvent<HTMLElement>) => {
            if (e.nativeEvent.isComposing) return
            const span = e.currentTarget
            const text = span.textContent ?? ''
            const bullets = [...(working.current.bullets ?? [])]
            const caret = (() => {
              const sel = window.getSelection()
              if (!sel || !sel.rangeCount || !span.contains(sel.anchorNode)) return text.length
              const range = sel.getRangeAt(0).cloneRange()
              range.selectNodeContents(span)
              range.setEnd(sel.anchorNode!, sel.anchorOffset)
              return range.toString().length
            })()
            // Retries until the new bullet exists so fast typing lands in it
            const focusBullet = (at: number, toEnd: boolean, tries = 10) => {
              const next = canvas.current?.querySelector<HTMLElement>(`[data-bullet="${at}"]`)
              if (!next) {
                if (tries > 0) requestAnimationFrame(() => focusBullet(at, toEnd, tries - 1))
                return
              }
              next.focus()
              const sel = window.getSelection()
              sel?.selectAllChildren(next)
              if (toEnd) sel?.collapseToEnd()
              else sel?.collapseToStart()
            }
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              splitBullet.current = `bullets.${i}`
              bullets.splice(i, 1, text.slice(0, caret).trimEnd(), text.slice(caret).trimStart())
              const richText = { ...(working.current.richText ?? {}) }
              delete richText[`bullets.${i}`]
              flushSync(() => edit({ bullets, richText: Object.keys(richText).length ? richText : undefined }))
              focusBullet(i + 1, false)
            } else if (e.key === 'Backspace' && caret === 0 && !text && bullets.length > 1) {
              e.preventDefault()
              splitBullet.current = `bullets.${i}`
              bullets.splice(i, 1)
              flushSync(() => edit({ bullets }))
              focusBullet(Math.max(0, i - 1), true)
            }
          },
        } as const)
      : {}
  const rich = (key: string, text: string) => {
    const html = slide.richText?.[key]
    return html && inlineText(html) === text
      ? <span dangerouslySetInnerHTML={{ __html: cleanInlineHtml(html) }} />
      : text
  }
  const visualStyle: VisualStyle = brand?.visualStyle && brand.visualStyle in LOOKS ? brand.visualStyle : 'editorial'
  const look = LOOKS[visualStyle]
  // `mono` uses ink for the accent.
  const accent = visualStyle === 'mono' ? look.ink : (slide.accent ?? brand?.accent ?? 'var(--accent)')
  const px = (n: number) => `${n * scale}px`
  // Type size only, never under 12pt; `deck_export` applies the same factor and floor.
  const type = (n: number) => `${Math.max(n * (slide.textScale ?? 1), units(FLOOR_PT)) * scale}px`
  // A size from the shared table, in points.
  const pt = (points: number) => type(units(points))
  // The title keeps its own size: 26pt; a long one wraps to a second line.
  const titleSize = `${units(titlePt(slide.title ?? '')) * scale}px`
  // Tint percentages match `deck_export._mix`.
  const tint = look.tint ? `color-mix(in srgb, ${accent} ${look.tint}%, ${look.bg})` : '#f2f2f2'
  const hair = look.hair
  const boxed = (extra?: React.CSSProperties): React.CSSProperties =>
    look.card === 'outlined'
      ? { background: look.bg, border: `1px solid ${hair}`, borderRadius: px(look.radius), ...extra }
      : { background: tint, borderRadius: px(look.radius), ...extra }
  const badge = (size: number): React.CSSProperties => ({
    width: px(size),
    height: px(size),
    background: accent,
    color: visualStyle === 'mono' ? look.bg : '#fff',
    borderRadius: look.badge === 'circle' ? '50%' : px(look.radius / 2),
  })
  // A pattern draws its own body (`PatternView`); the generic shapes below stay out of its way.
  const pattern = patternOf(slide.layout)
  const rows = pattern ? [] : (slide.rows ?? [])
  const metrics = pattern ? [] : (slide.metrics ?? [])
  const paired = pairedLayout(slide)
  const pairs = (paired ? (slide[paired] ?? []) : []).filter(
    ([left, right]) => left?.trim() && right?.trim(),
  )
  // How a card row fills its cards, as `deck_export._card_style`: 'marked' (number, larger
  // words) at three lines or fewer, 'large' while larger words still fit the 100-unit card.
  const cardSpan = (400 - 2 * PAD_X - 8 * (pairs.length - 1)) / Math.max(pairs.length, 1) - 14
  const cardScale = slide.textScale ?? 1
  const cardText = units(TYPE.cardTextShort) * cardScale
  const cardMost = Math.max(0, ...pairs.map(([, text]) => lines(text, cardText, cardSpan)))
  const cardStyle: '' | 'marked' | 'large' =
    slide.layout !== 'cards' || pairs.length === 0 || pairs.some(([name]) => lines(name, units(TYPE.cardNameShort) * cardScale, cardSpan) > 1)
      ? ''
      : cardMost <= 3
        ? 'marked'
        : units(16 + TYPE.cardNameShort * cardScale * 1.4 + 8 + cardMost * TYPE.cardTextShort * cardScale * LEADING.cardText + 14) <= 100
          ? 'large'
          : ''
  const chart = pattern ? undefined : slide.chart
  const contentElement: SlideElement = pattern
    ? pattern.shape === 'chart' ? 'chart' : pattern.shape === 'metrics' ? 'metrics' : 'cards'
    : chart
    ? 'chart'
    : rows.length
      ? 'table'
      : metrics.length
        ? 'metrics'
        : pairs.length
          ? 'cards'
          : 'content'
  const pending = !hasContent(slide)
  // Deck-drawn figure spans the body as a band; beside text it is unreadable
  const figured = Boolean(slide.diagram?.source)
  const figureAlone = figured && !hasWords(slide)
  // A picture without words takes the whole content area, as in the exporters.
  const imageAlone = Boolean(slide.image?.src) && !figured && !hasWords(slide)
  useLayoutEffect(() => {
    if (!onOverflow || !canvas.current) return
    const root = canvas.current
    const measure = () => {
      // A cover's decorations (a circle, a band) run past its edges on purpose: its own boxes only.
      const own = Array.from(root.querySelectorAll<HTMLElement>('[data-overflow-box]'))
      const boxes = root.dataset.cover !== undefined ? own : [root, ...own]
      onOverflow(boxes.some((box) => box.scrollHeight > box.clientHeight + 2 || box.scrollWidth > box.clientWidth + 2))
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(root)
    return () => observer.disconnect()
  }, [onOverflow, slide])
  // Two columns only with enough bullets to fill them.
  const twoColumn = slide.layout === 'two-column' && (slide.bullets?.length ?? 0) >= 5
  // Table type size from the row count, so it stays on the slide; `deck_export` scales the same way.
  const dense = { size: tableSize(rows.length), pad: tablePad(rows.length), shares: columnShares(rows) }
  // Row heights must match `deck_export` (`min(72, room/n)`, `min(56, room/n)` of 540 units)
  const stack = (() => {
    const body = BODY_BOTTOM - BODY_TOP - 4
    const count = Math.max(pairs.length, 1)
    const gap = 4
    const height = Math.min(30, (body - gap * (count - 1)) / count)
    const band = Math.max(units(TYPE.bandMin), Math.min(units(TYPE.bandMax), height / 3))
    const step = Math.min(23, body / count)
    const line = Math.max(units(TYPE.lineMin), Math.min(units(TYPE.lineMax), step / 2.3))
    // Left label width from character count (Korean glyph ≈ 1em), between the floor and a third of the slide.
    const widest = (index: number, floor: number, size: number) =>
      Math.round(
        Math.max(
          floor,
          Math.min(
            96,
            Math.max(0, ...pairs.map(([...pair]) => (pair[index] ?? '').length)) * size * 0.95,
          ),
        ),
      )

    return {
      gap,
      height,
      band,
      pad: Math.max(1.5, (height - band * 1.5) / 2),
      step,
      line,
      bandLabel: widest(0, 62, band),
      stepLabel: widest(0, 52, line),
    }
  })()

  if (COVERS.includes(slide.layout)) {
    const closing = slide.layout === 'closing'
    // Cover composition per look; `deck_export` composes the same six.
    const onAccent = look.cover === 'gradient' || look.cover === 'glow'
    const coverInk = onAccent ? '#fff' : look.ink
    const coverMuted = onAccent ? 'rgba(255,255,255,0.8)' : look.muted
    const coverMark = onAccent ? 'rgba(255,255,255,0.9)' : accent
    const background =
      look.cover === 'gradient'
        ? `linear-gradient(135deg, ${accent}, color-mix(in srgb, ${accent} ${visualStyle === 'poster' ? 48 : 62}%, #111827))`
        : look.cover === 'wash'
          ? `linear-gradient(145deg, color-mix(in srgb, ${accent} 10%, #fff), #fff 70%)`
          : look.bg
    const inSplit = look.cover === 'split'
    return (
      <div
        ref={canvas}
        data-cover=""
        className="relative flex size-full flex-col justify-center overflow-hidden"
        style={{
          background,
          padding: px(34),
          paddingLeft: inSplit ? px(34 + 160 + 20) : px(34),
          fontFamily: fontFamilyFor(brand?.font),
          ...KOREAN_WRAP,
        }}
      >
        {visualStyle === 'poster' && <div className="absolute rounded-full border border-white/20" style={{ width: px(150), height: px(150), right: px(-35), top: px(-45) }} />}
        {look.cover === 'glow' && (
          <div className="absolute rounded-full" style={{ width: px(260), height: px(260), right: px(-90), bottom: px(-120), background: `radial-gradient(circle at 40% 40%, color-mix(in srgb, ${accent} 70%, transparent), transparent 68%)` }} />
        )}
        {look.cover === 'paper' && (
          <div className="absolute rounded-full" style={{ width: px(190), height: px(190), right: px(-60), top: px(18), background: accent, opacity: 0.9 }} />
        )}
        {inSplit && (
          <>
            <div className="absolute inset-y-0 left-0" style={{ width: px(160), background: accent }} />
            <div className="absolute font-black tabular-nums" style={{ left: px(26), bottom: px(22), fontSize: pt(TYPE.splitNumber), color: 'rgba(255,255,255,0.35)', lineHeight: 1 }}>
              {slide.layout === 'section' && slide.number ? slide.number.replace('.', '') : closing ? 'END' : '01'}
            </div>
          </>
        )}
        {look.cover === 'brackets' && (
          <>
            <div className="absolute" style={{ left: px(26), top: px(28), width: px(22), height: px(30), borderLeft: `${px(2.5)} solid ${look.ink}`, borderTop: `${px(2.5)} solid ${look.ink}` }} />
            <div className="absolute" style={{ right: px(26), bottom: px(28), width: px(22), height: px(30), borderRight: `${px(2.5)} solid ${look.ink}`, borderBottom: `${px(2.5)} solid ${look.ink}` }} />
          </>
        )}
        {slide.layout === 'section' && slide.number && !inSplit ? (
          <div
            style={{
              fontSize: pt(TYPE.sectionNumber),
              fontWeight: 700,
              color: onAccent ? 'rgba(255,255,255,0.7)' : accent,
              marginBottom: px(6),
            }}
          >
            {slide.number}
          </div>
        ) : look.cover === 'brackets' ? null : (
          <div
            style={{
              width: px(44),
              height: px(3),
              background: coverMark,
              marginBottom: px(18),
            }}
          />
        )}
        <h3
          style={{ ...BALANCED, fontSize: pt(closing ? TYPE.closing : visualStyle === 'poster' ? TYPE.coverPoster : visualStyle === 'mono' ? TYPE.coverMono : TYPE.cover), fontWeight: visualStyle === 'minimal' ? 600 : look.titleWeight + 50, lineHeight: 1.2, color: coverInk, maxWidth: visualStyle === 'editorial' ? '78%' : look.cover === 'paper' ? '62%' : undefined, letterSpacing: px(look.tracking * 1.5) }}
          {...typed('title', (text) => ({ title: text }))}
          {...selectable('title')}
        >
          {rich('title', (slide.layout === 'section' && slide.number ? unnumbered(slide.title) : slide.title) || (closing ? t('마무리') : ''))}
        </h3>
        {closing && slide.bullets && slide.bullets.length > 0 && (
          <ul style={{ marginTop: px(12), fontSize: pt(TYPE.closingBullets), lineHeight: LEADING.body, color: onAccent ? 'rgba(255,255,255,0.92)' : look.ink }}>
            {slide.bullets.slice(0, 3).map((b, i) => (
              <li key={i} className="flex gap-2">
                <span style={{ color: onAccent ? 'rgba(255,255,255,0.6)' : accent }}>—</span>
                <span
                  {...typed(`bullets.${i}`, (text) => ({
                    bullets: (working.current.bullets ?? []).map((old, at) => (at === i ? text : old)),
                  }))}
                  {...bulletKeys(i)}
                >
                  {rich(`bullets.${i}`, b)}
                </span>
              </li>
            ))}
          </ul>
        )}
        {closing && slide.body ? (
          <p
            className="absolute"
            style={{ left: inSplit ? px(34 + 180) : px(34), bottom: px(30), fontSize: pt(TYPE.closingBody), fontWeight: 700, color: onAccent ? '#fff' : accent }}
            {...typed('body', (text) => ({ body: text }))}
          >
            {rich('body', slide.body)}
          </p>
        ) : slide.body && (
          <p
            style={{
              fontSize: pt(TYPE.coverBody),
              marginTop: px(12),
              lineHeight: 1.5,
              color: coverMuted,
            }}
            {...typed('body', (text) => ({ body: text }))}
          >
            {rich('body', slide.body)}
          </p>
        )}
      </div>
    )
  }

  return (
    <div
      ref={canvas}
      className="relative flex size-full flex-col overflow-hidden"
      style={{
        background: look.bg,
        color: look.ink,
        // Title at 24; the body box ends at `BODY_BOTTOM`, above the foot rule.
        paddingTop: px(24),
        paddingLeft: px(look.ornament === 'gutter' ? 40 : PAD_X),
        paddingRight: px(PAD_X),
        paddingBottom: px(225 - BODY_BOTTOM),
        ...KOREAN_WRAP,
      }}
    >
      {/* Body-slide ornament, one per look. */}
      {look.ornament === 'top-band' && <div className="absolute inset-x-0 top-0" style={{ height: px(6), background: accent }} />}
      {look.ornament === 'left-bar' && <div className="absolute inset-y-0 left-0" style={{ width: px(8), background: accent }} />}
      {look.ornament === 'corner-circle' && <div className="absolute rounded-full" style={{ width: px(70), height: px(70), right: px(-30), top: px(-35), background: `color-mix(in srgb, ${accent} 12%, transparent)` }} />}
      {look.ornament === 'bottom-rule' && <div className="absolute inset-x-0 bottom-0" style={{ height: px(4), background: `linear-gradient(90deg, ${accent}, transparent)` }} />}
      {look.ornament === 'gutter' && (
        <>
          <div className="absolute inset-y-0 left-0" style={{ width: px(3), background: accent }} />
          {index !== undefined && <span className="absolute font-black tabular-nums" style={{ left: px(12), bottom: px(30), fontSize: pt(TYPE.gutterNumber), color: accent, lineHeight: 1 }}>{String(index + 1).padStart(2, '0')}</span>}
        </>
      )}
      {look.ornament === 'frame' && <div className="pointer-events-none absolute" style={{ inset: px(10), border: `1px solid ${look.ink}` }} />}
      {look.ornament === 'bottom-band' && <div className="absolute inset-x-0 bottom-0" style={{ height: px(22), background: tint }} />}
      {visualStyle === 'poster' && index !== undefined && <span className="absolute font-black tabular-nums" style={{ right: px(22), top: px(13), fontSize: pt(TYPE.posterNumber), color: `color-mix(in srgb, ${accent} 14%, transparent)` }}>{String(index + 1).padStart(2, '0')}</span>}

      {slide.layout === 'statement' ? (
        <div className="flex flex-1 flex-col items-center justify-center text-center">
          <div style={{ width: px(26), height: px(2), background: accent, marginBottom: px(14) }} />
          <p
            style={{ ...BALANCED, fontSize: pt(TYPE.statement), fontWeight: look.titleWeight + 50, lineHeight: 1.25, color: accent, maxWidth: '86%', letterSpacing: px(look.tracking) }}
            {...typed('title', (text) => ({ title: text }))}
            {...selectable('title')}
          >
            {rich('title', slide.title)}
          </p>
          {slide.body && (
            <p
              style={{ fontSize: pt(TYPE.statementBody), marginTop: px(10), color: look.muted, lineHeight: 1.5, maxWidth: '74%' }}
              {...typed('body', (text) => ({ body: text }))}
            >
              {rich('body', slide.body)}
            </p>
          )}
        </div>
      ) : slide.layout === 'quote' && slide.body ? (
        <div className="flex flex-1 flex-col justify-center">
          <p style={{ fontSize: pt(TYPE.quote), fontWeight: 600, lineHeight: 1.4, color: accent }}>
            “<span {...typed('body', (text) => ({ body: text }))}>{rich('body', slide.body)}</span>”
          </p>
          <p
            style={{ fontSize: pt(TYPE.quoteBy), marginTop: px(10), color: look.muted }}
            {...typed('title', (text) => ({ title: text }))}
          >
            {rich('title', slide.title)}
          </p>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col">
          <h3
            style={{ ...BALANCED, fontSize: titleSize, fontWeight: look.titleWeight, lineHeight: LEADING.title, letterSpacing: px(look.tracking) }}
            {...typed('title', (text) => ({ title: text }))}
            {...selectable('title')}
          >
            {rich('title', slide.title)}
          </h3>
          <div
            style={{
              width: px(26),
              height: px(2),
              background: accent,
              marginTop: px(6),
              marginBottom: px(12),
            }}
          />
          <div className="flex min-h-0 flex-1" style={{ gap: px(16) }}>
            <div
              className={cn(
                'flex min-w-0 flex-1 flex-col',
                // Paired shapes cannot overflow so they centre; centring overflowing bullets would clip both ends
                (PAIRED.includes(slide.layout as (typeof PAIRED)[number]) || pattern) && 'justify-center',
                figured && 'hidden',
              )}
              data-overflow-box
              style={{ order: slide.image?.position === 'left' ? 2 : 1 }}
              {...selectable(contentElement)}
            >
              {pairs.length > 0 && slide.layout === 'bands' && (
                <div className="flex flex-col" style={{ gap: px(stack.gap) }}>
                  {pairs.map(([name, text], i) => (
                    <div
                      key={i}
                      className="flex items-stretch overflow-hidden"
                      style={{ gap: px(5), height: px(stack.height) }}
                    >
                      <div
                        className="grid shrink-0 place-items-center text-center"
                        style={{
                          width: px(stack.bandLabel),
                          background: accent,
                          color: visualStyle === 'mono' ? look.bg : '#fff',
                          fontSize: type(stack.band),
                          fontWeight: 700,
                          padding: `${px(stack.pad)} ${px(4)}`,
                          borderRadius: px(look.radius / 2),
                        }}
                      >
                        {name}
                      </div>
                      <div
                        className="flex min-w-0 flex-1 items-center"
                        style={boxed({
                          fontSize: type(stack.band),
                          lineHeight: 1.5,
                          padding: `${px(stack.pad)} ${px(12)}`,
                        })}
                      >
                        {text}
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {pairs.length > 0 && slide.layout === 'tiles' && (
                <div className="flex" style={{ gap: px(11), marginTop: px(8) }}>
                  {pairs.map(([mark, name], i) => (
                    <div key={i} className="flex min-w-0 flex-1 flex-col items-center">
                      <div
                        className="grid aspect-square w-full place-items-center"
                        style={{
                          maxWidth: px(62),
                          background: accent,
                          color: visualStyle === 'mono' ? look.bg : '#fff',
                          fontSize: pt(TYPE.tileMark),
                          fontWeight: 700,
                          borderRadius: look.badge === 'circle' ? '50%' : px(look.radius / 2),
                        }}
                      >
                        {mark}
                      </div>
                      <div
                        className="text-center"
                        style={{ fontSize: pt(TYPE.tileName), marginTop: px(7), color: look.muted }}
                      >
                        {name}
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {pairs.length > 0 && slide.layout === 'steps' && (
                <div className="relative flex" style={{ gap: px(8), marginTop: px(8) }}>
                  {pairs.length > 1 && (
                    <div className="absolute" style={{ left: px(11), right: `calc(${100 / pairs.length}% - ${px(11)})`, top: px(10), height: px(1), background: tint }} />
                  )}
                  {pairs.map(([name, text], i) => (
                    <div key={i} className="relative flex min-w-0 flex-1 flex-col">
                      <div
                        className="grid place-items-center"
                        style={{ ...badge(22), fontSize: pt(TYPE.stepBadge), fontWeight: 700 }}
                      >
                        {String(i + 1).padStart(2, '0')}
                      </div>
                      <div style={{ fontSize: pt(TYPE.stepName), fontWeight: 700, marginTop: px(7), lineHeight: 1.3 }}>{name}</div>
                      <div style={{ fontSize: pt(TYPE.stepText), marginTop: px(3), color: look.muted, lineHeight: LEADING.stepText }}>{text}</div>
                    </div>
                  ))}
                </div>
              )}
              {pairs.length > 0 && slide.layout === 'cards' && (
                <div className="flex" style={{ gap: px(8), marginTop: px(4), height: px(cardStyle === 'marked' ? BODY_BOTTOM - BODY_TOP - units(24) : 100) }}>
                  {pairs.map(([name, text], i) =>
                    cardStyle ? (
                      // larger name and text; when short, a number at the top and the words at the foot
                      <div
                        key={i}
                        className="flex min-w-0 flex-1 flex-col overflow-hidden"
                        style={boxed({ borderTop: `${px(2)} solid ${accent}`, padding: `${px(8)} ${px(7)}` })}
                      >
                        {cardStyle === 'marked' && (
                          <div style={{ fontSize: pt(TYPE.cardMark), fontWeight: 700, color: `color-mix(in srgb, ${accent} 45%, ${tint})`, lineHeight: 1.3 }}>{String(i + 1).padStart(2, '0')}</div>
                        )}
                        <div style={{ fontSize: pt(TYPE.cardNameShort), fontWeight: 700, color: accent, lineHeight: 1.4, marginTop: cardStyle === 'marked' ? 'auto' : 0 }}>{name}</div>
                        <div style={{ fontSize: pt(TYPE.cardTextShort), marginTop: px(3), lineHeight: LEADING.cardText, minHeight: cardStyle === 'marked' ? `calc(${pt(TYPE.cardTextShort)} * ${LEADING.cardText * cardMost})` : undefined }}>{text}</div>
                      </div>
                    ) : (
                      <div
                        key={i}
                        className="flex min-w-0 flex-1 flex-col overflow-hidden"
                        style={boxed({ borderTop: `${px(2)} solid ${accent}`, padding: `${px(8)} ${px(7)}` })}
                      >
                        <div style={{ fontSize: pt(TYPE.cardName), fontWeight: 700, color: accent, lineHeight: 1.3 }}>{name}</div>
                        <div style={{ fontSize: pt(TYPE.cardText), marginTop: px(5), lineHeight: LEADING.cardText }}>{text}</div>
                      </div>
                    ),
                  )}
                </div>
              )}
              {pairs.length > 0 && slide.layout === 'timeline' && (
                <div className="flex flex-col">
                  {pairs.map(([when, what], i) => (
                    <div
                      key={i}
                      className="flex overflow-hidden"
                      style={{ gap: px(9), height: px(stack.step) }}
                    >
                      <div
                        className="shrink-0 text-right"
                        style={{
                          width: px(stack.stepLabel),
                          color: accent,
                          fontSize: type(stack.line),
                          fontWeight: 700,
                          paddingTop: px(2),
                          lineHeight: 1.2,
                        }}
                      >
                        {when}
                      </div>
                      <div className="relative flex shrink-0 flex-col items-center">
                        <div
                          style={{
                            width: px(5),
                            height: px(5),
                            marginTop: px(4),
                            background: accent,
                            borderRadius: '50%',
                          }}
                        />
                        {i < pairs.length - 1 && (
                          <div className="flex-1" style={{ width: px(1), background: tint }} />
                        )}
                      </div>
                      <div
                        className="min-w-0 flex-1"
                        style={{
                          fontSize: type(stack.line),
                          lineHeight: 1.5,
                          paddingBottom: px(6),
                        }}
                      >
                        {what}
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {pattern && (
                <PatternView
                  slide={slide}
                  pattern={pattern}
                  kit={{
                    accent,
                    look,
                    tint,
                    onAccent: visualStyle === 'mono' ? look.bg : '#fff',
                    px,
                    pt,
                    scale,
                    boxed,
                    typed,
                    rich,
                    current: () => working.current,
                    gutter: look.ornament === 'gutter',
                  }}
                />
              )}
              {chart && <SlideChart chart={chart} accent={accent} scale={scale} />}
              {metrics.length > 0 && slide.layout === 'big-number' && (
                <div className="flex flex-1 flex-col justify-center">
                  <div className="flex items-baseline" style={{ gap: px(8) }}>
                    <span
                      style={{ fontSize: pt(TYPE.bigNumber), fontWeight: 750, lineHeight: 1, color: accent }}
                      {...typed('metrics.0.0', (text) => ({ metrics: [[text, working.current.metrics?.[0]?.[1] ?? '']] }))}
                    >
                      {rich('metrics.0.0', metrics[0][0])}
                    </span>
                    <span
                      style={{ fontSize: pt(TYPE.bigNumberLabel), color: look.muted }}
                      {...typed('metrics.0.1', (text) => ({ metrics: [[working.current.metrics?.[0]?.[0] ?? '', text]] }))}
                    >
                      {rich('metrics.0.1', metrics[0][1])}
                    </span>
                  </div>
                  {slide.body && (
                    <p style={{ fontSize: pt(TYPE.bigNumberBody), marginTop: px(10), lineHeight: 1.5 }} {...typed('body', (text) => ({ body: text }))}>
                      {rich('body', slide.body)}
                    </p>
                  )}
                </div>
              )}
              {metrics.length > 0 && slide.layout !== 'big-number' && (
                <div className="flex" style={{ gap: px(12), marginTop: px(6) }}>
                  {metrics.map(([figure, label], i) => (
                    <div
                      key={i}
                      className="min-w-0 flex-1"
                      style={boxed({
                        borderTop: `${px(2)} solid ${accent}`,
                        padding: `${px(14)} ${px(14)} ${px(16)}`,
                      })}
                    >
                      <div
                        style={{
                          fontSize: pt(TYPE.metric),
                          fontWeight: 700,
                          lineHeight: 1.1,
                          color: accent,
                        }}
                        {...typed(`metrics.${i}.0`, (text) => ({
                          metrics: (working.current.metrics ?? []).map((m, at) =>
                            at === i ? ([text, m[1]] as [string, string]) : m,
                          ),
                        }))}
                      >
                        {rich(`metrics.${i}.0`, figure)}
                      </div>
                      <div
                        style={{ fontSize: pt(TYPE.metricLabel), marginTop: px(5), color: look.muted }}
                        {...typed(`metrics.${i}.1`, (text) => ({
                          metrics: (working.current.metrics ?? []).map((m, at) =>
                            at === i ? ([m[0], text] as [string, string]) : m,
                          ),
                        }))}
                      >
                        {rich(`metrics.${i}.1`, label)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {rows.length > 0 && (
                <div className="min-h-0 overflow-hidden">
                <table
                  style={{
                    fontSize: type(dense.size),
                    lineHeight: LEADING.table,
                    width: '100%',
                    borderCollapse: 'collapse',
                    tableLayout: 'fixed',
                  }}
                >
                  <colgroup>
                    {dense.shares.map((share, c) => (
                      <col key={c} style={{ width: `${share * 100}%` }} />
                    ))}
                  </colgroup>
                  <tbody>
                    {rows.map((row, r) => (
                      <tr
                        key={r}
                        style={{
                          background: r === 0 ? accent : r % 2 === 0 ? tint : 'transparent',
                          borderBottom: r === 0 ? 'none' : `1px solid ${hair}`,
                        }}
                      >
                        {(r > 0 && sharedValue(row, dense.shares.length) !== null ? row.slice(0, 2) : row).map((cell, c, shown) => (
                          <td
                            key={c}
                            colSpan={shown.length < row.length && c === 1 ? row.length - 1 : undefined}
                            style={{
                              padding: `${px(dense.pad)} ${px(9)}`,
                              verticalAlign: 'top',
                              wordBreak: 'keep-all',
                              fontWeight: r === 0 || c === 0 ? 600 : 400,
                              color: r === 0 ? (visualStyle === 'mono' ? look.bg : '#fff') : look.ink,
                            }}
                            {...typed(`rows.${r}.${c}`, (text) => ({
                              // a spanned value writes every cell it covers
                              rows: (working.current.rows ?? []).map((row2, ri) =>
                                ri === r ? row2.map((cell2, ci) => (ci === c || (c === 1 && ci > 1 && shown.length < row.length) ? text : cell2)) : row2,
                              ),
                            }))}
                          >
                            {rich(`rows.${r}.${c}`, cell)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                </div>
              )}
              {slide.bullets && slide.layout === 'agenda' && (
                <ol
                  style={{
                    fontSize: pt(TYPE.agenda),
                    lineHeight: LEADING.agenda,
                    ...(slide.bullets.length > 4 ? { columnCount: 2, columnGap: px(20) } : null),
                  }}
                >
                  {slide.bullets.map((b, i) => (
                    <li
                      key={i}
                      className="flex items-baseline"
                      style={{ gap: px(10), padding: `${px(5)} 0`, borderBottom: `1px solid ${hair}`, breakInside: 'avoid' }}
                    >
                      <span className="tabular-nums" style={{ color: accent, fontWeight: 700, fontSize: pt(TYPE.agendaNumber) }}>
                        {String(i + 1).padStart(2, '0')}
                      </span>
                      <span
                        {...typed(`bullets.${i}`, (text) => ({
                          bullets: (working.current.bullets ?? []).map((old, at) => (at === i ? text : old)),
                        }))}
                        {...bulletKeys(i)}
                      >
                        {rich(`bullets.${i}`, unnumbered(b))}
                      </span>
                    </li>
                  ))}
                </ol>
              )}
              {slide.bullets &&
                !pattern &&
                slide.layout !== 'agenda' &&
                rows.length === 0 &&
                metrics.length === 0 &&
                pairs.length === 0 &&
                !chart && (
                <ul
                  style={{
                    fontSize: pt(twoColumn ? TYPE.bodyNarrow : TYPE.body),
                    lineHeight: look.leading,
                    ...(twoColumn ? { columnCount: 2, columnGap: px(20) } : null),
                  }}
                >
                  {slide.bullets.map((b, i) => (
                    <li key={i} className="flex gap-2" style={{ breakInside: 'avoid', marginTop: i === 0 || (twoColumn && i === Math.ceil(slide.bullets!.length / 2)) ? 0 : `${BULLET_GAP}em` }}>
                      <span style={{ color: accent }}>•</span>
                      <span
                        {...typed(`bullets.${i}`, (text) => ({
                          bullets: (working.current.bullets ?? []).map((old, at) =>
                            at === i ? text : old,
                          ),
                        }))}
                        {...bulletKeys(i)}
                      >
                        {rich(`bullets.${i}`, b)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              {slide.body &&
                !pattern &&
                !slide.bullets?.length &&
                pairs.length === 0 &&
                rows.length === 0 &&
                metrics.length === 0 &&
                !chart && (
                <p
                  style={{ fontSize: pt(TYPE.paragraph), color: look.muted, marginTop: px(2), lineHeight: look.leading }}
                  {...typed('body', (text) => ({ body: text }))}
                >
                  {rich('body', slide.body)}
                </p>
              )}
              {pending && !slide.image && (
                <p style={{ fontSize: type(12), color: '#aaa', marginTop: px(6) }}>
                  {writing ? t('쓰는 중…') : t('내용이 비었습니다 — 텍스트 수정으로 채워 주세요.')}
                </p>
              )}
            </div>
            {(slide.diagram?.source || slide.image?.src) && (
              <div
                className={cn('flex min-h-0 shrink-0 flex-col overflow-hidden', figured && !figureAlone ? 'justify-start' : 'justify-center', selectedElement === 'image' && 'ring-2 ring-accent ring-offset-2')}
                style={{
                  width: pending || figured || imageAlone ? '100%' : ({ small: '32%', medium: '42%', large: '54%', full: '100%' }[slide.image?.size ?? 'large']),
                  order: (slide.image?.position ?? 'right') === 'left' ? 1 : 2,
                  gap: px(6),
                }}
                {...selectable('image')}
              >
                {figured ? (
                  // Beside words the figure takes what they leave: the words are never cut.
                  <div
                    className={cn('flex min-h-0 w-full justify-center', figureAlone ? 'shrink-0' : 'flex-1')}
                    style={figureAlone ? { height: '100%' } : { maxHeight: '62%' }}
                  >
                    {/* The server drew this figure from the deck file's shapes: shown as it is. */}
                    {slide.image?.renderer === 'pptx' && slide.image.src ? (
                      <img
                        src={slide.image.src}
                        alt={slide.image.caption || slide.diagram?.caption || t('그림')}
                        className="max-h-full min-h-0 w-full object-contain"
                      />
                    ) : (
                      <SlideFigure slide={slide} accent={accent} look={look} artifactId={artifactId} />
                    )}
                  </div>
                ) : slide.image?.src ? (
                  <img
                    src={slide.image.src}
                    alt={slide.image.caption || t('그림')}
                    className={cn(
                      'min-h-0 w-full',
                      slide.image.fit === 'cover' ? 'flex-1 object-cover' : 'max-h-full object-contain',
                    )}
                  />
                ) : null}
                {figured && !figureAlone && slide.layout === 'cards' && pairs.length > 0 && (
                  <div className="flex shrink-0" style={{ gap: px(8) }}>
                    {pairs.map(([name, text], i) => (
                      <div
                        key={i}
                        className="flex min-w-0 flex-1 flex-col"
                        style={boxed({ borderTop: `${px(2)} solid ${accent}`, padding: `${px(5)} ${px(6)}` })}
                      >
                        <div style={{ fontSize: pt(14), fontWeight: 700, color: accent, lineHeight: 1.3 }}>{name}</div>
                        <div style={{ fontSize: pt(12), marginTop: px(3), lineHeight: 1.35 }}>{text}</div>
                      </div>
                    ))}
                  </div>
                )}
                {figured && !figureAlone && slide.layout !== 'cards' && (
                  <ul className="m-0 flex shrink-0 list-none flex-col p-0" style={{ gap: px(2) }}>
                    {(slide.bullets ?? []).map((line, i) => (
                      <li key={i} className="flex" style={{ gap: px(6), fontSize: pt(14), lineHeight: 1.45 }}>
                        <span style={{ color: accent }}>•</span>
                        <span className="min-w-0">{line}</span>
                      </li>
                    ))}
                    {!slide.bullets?.length && slide.body && (
                      <li style={{ fontSize: pt(14), lineHeight: 1.45, color: look.muted }}>{slide.body}</li>
                    )}
                  </ul>
                )}
                {(figureAlone || !figured) && captionOf(slide) && (
                  <p style={{ fontSize: pt(TYPE.caption), color: look.muted, marginTop: px(4) }}>
                    {captionOf(slide)}
                  </p>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {index !== undefined && total !== undefined && (
        <div
          className="absolute flex items-center justify-between"
          style={{
            left: px(28),
            right: px(28),
            bottom: px(10),
            paddingTop: px(7),
            borderTop: `1px solid ${hair}`,
          }}
        >
          <span className="flex min-w-0 items-center" style={{ gap: px(6) }}>
            {brand?.logo && (
              <img
                src={brand.logo}
                alt=""
                className="shrink-0 object-contain"
                style={{ height: px(9), maxWidth: px(50) }}
              />
            )}
            <span
              className="min-w-0 truncate"
              style={{ fontSize: pt(TYPE.footer), letterSpacing: px(0.3), color: look.faint }}
            >
              {deckTitle}
            </span>
          </span>
          {brand?.footer && (
            <span
              className="min-w-0 truncate"
              style={{
                fontSize: pt(TYPE.footer),
                letterSpacing: px(0.3),
                color: look.faint,
                marginLeft: px(8),
                marginRight: px(8),
              }}
            >
              {brand.footer}
            </span>
          )}
          <span
            className="grid shrink-0 place-items-center"
            style={{
              minWidth: px(15),
              height: px(15),
              padding: `0 ${px(4)}`,
              background: accent,
              color: '#fff',
              fontSize: pt(TYPE.pageNumber),
              fontWeight: 700,
            }}
          >
            {index + 1}
          </span>
        </div>
      )}
    </div>
  )
}

/** Deck-drawn figure, live from its mermaid; on the editor's stage the raster is stored once for the exporters. */
function SlideFigure({ slide, accent, look, artifactId }: { slide: Slide; accent: string; look: Look; artifactId?: string }) {
  const t = useT()
  const host = useRef<HTMLDivElement>(null)
  const [failed, setFailed] = useState(false)
  const refreshArtifact = useStore((s) => s.refreshArtifact)
  const source = slide.diagram?.source ?? ''
  const key = slide.diagram?.key ?? ''
  const stored = Boolean(slide.image?.diagram && slide.image.src)
  const slideId = slide.id

  useEffect(() => {
    let live = true
    const node = host.current
    if (!node || !source.trim()) return
    setFailed(false)
    void (async () => {
      const drawn = await drawIntoFitting(
        node,
        source,
        slideTheme({ accent, ink: look.ink, muted: look.muted }),
        FRAMES.slide,
      )
      if (!live) return
      if (!drawn) {
        setFailed(true)
        return
      }
      // Mermaid theme variables do not reach `:::hot`; the highlight is a stylesheet.
      const style = document.createElementNS('http://www.w3.org/2000/svg', 'style')
      style.textContent = paperStyles(accent)
      drawn.prepend(style)
      // Every figure in a deck has the body box's footprint; the frame is what is shown and stored.
      const frame = frameElement(drawn, FRAMES.slide)
      const styled = new XMLSerializer().serializeToString(frame)
      frame.removeAttribute('width')
      frame.removeAttribute('height')
      frame.style.width = '100%'
      frame.style.height = '100%'
      frame.style.maxWidth = 'none'
      node.replaceChildren(frame)
      if (artifactId && !stored) {
        const png = await rasterise(styled, 1)
        if (!png || !live) return
        try {
          await artifactsApi.storeSlideDiagram(artifactId, slideId, key, png)
          if (live) void refreshArtifact(artifactId)
        } catch {
          // A missing raster only costs the exporters this figure; the panel still shows it.
        }
      }
    })()
    return () => {
      live = false
    }
  }, [source, key, accent, look.ink, look.muted, artifactId, stored, slideId, refreshArtifact])

  if (failed) {
    return (
      <p className="text-center" style={{ fontSize: '11px', color: look.muted }}>
        {t('도식을 그리지 못했습니다. 잠시 뒤 다시 시도하세요.')}
      </p>
    )
  }
  return <div ref={host} className="min-h-0 w-full flex-1 [&_svg]:block" />
}

/** Inserts an image artifact into a slide; the server embeds it as a `data:` URI. */
export function PresentStage({
  title,
  index,
  count,
  onIndex,
  onClose,
  notes,
  outline,
  children,
}: {
  title: string
  index: number
  count: number
  onIndex: (i: number) => void
  onClose: () => void
  /** Presenter notes; omitted for decks without them. */
  notes?: ReactNode
  /** Slide titles for the jump list. */
  outline?: string[]
  children: ReactNode
}) {
  const t = useT()
  const [showNotes, setShowNotes] = useState(true)
  const [showList, setShowList] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [fullscreen, setFullscreen] = useState(false)
  const stageRef = useRef<HTMLDivElement>(null)
  const timerStart = useRef(0)

  useEffect(() => {
    timerStart.current = Date.now()
    const timer = window.setInterval(() => setElapsed(Math.floor((Date.now() - timerStart.current) / 1000)), 1000)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    const changed = () => setFullscreen(document.fullscreenElement === stageRef.current)
    document.addEventListener('fullscreenchange', changed)
    return () => document.removeEventListener('fullscreenchange', changed)
  }, [])

  const toggleFullscreen = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen()
      else await stageRef.current?.requestFullscreen()
    } catch {
      // Fullscreen can be refused; the overlay still works.
    }
  }

  const close = () => {
    if (document.fullscreenElement === stageRef.current) void document.exitFullscreen()
    onClose()
  }

  const clock = `${String(Math.floor(elapsed / 60)).padStart(2, '0')}:${String(elapsed % 60).padStart(2, '0')}`

  // Capture phase, stopped here: a bubbling Escape would also close the host dialog.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const keys = ['Escape', 'ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', ' ', 'n', 'N']
      if (!keys.includes(e.key)) return
      e.preventDefault()
      e.stopPropagation()
      if (e.key === 'Escape') {
        if (document.fullscreenElement === stageRef.current) void document.exitFullscreen()
        onClose()
      }
      if (['ArrowRight', 'ArrowDown', 'PageDown', ' '].includes(e.key)) onIndex(Math.min(index + 1, count - 1))
      if (['ArrowLeft', 'ArrowUp', 'PageUp'].includes(e.key)) onIndex(Math.max(index - 1, 0))
      if (e.key.toLowerCase() === 'n') setShowNotes((s) => !s)
    }
    document.addEventListener('keydown', onKey, true)
    return () => document.removeEventListener('keydown', onKey, true)
  }, [index, count, onIndex, onClose])

  // Portalled to body: an animated ancestor would make `fixed` resolve against itself.
  return createPortal(
    <div ref={stageRef} role="dialog" aria-label={t('발표 모드')} className="fixed inset-0 z-50 flex flex-col bg-black">
      <div className="flex items-center gap-2 px-4 py-2 text-white/70">
        <Presentation size={14} className="shrink-0" />
        {/* Title gives way first, so the controls stay on a phone screen. */}
        <span className="min-w-0 flex-1 truncate text-base">{title}</span>
        <span className="shrink-0 text-base tabular-nums">
          {index + 1} / {count}
        </span>
        <button
          onClick={() => {
            timerStart.current = Date.now()
            setElapsed(0)
          }}
          aria-label={t('발표 시간 다시 시작')}
          title={t('누르면 발표 시간을 0으로 되돌립니다')}
          className="rounded-control px-2 py-1 font-mono text-sm tabular-nums transition-colors hover:bg-white/10"
        >
          {clock}
        </button>
        {outline && (
          <button
            onClick={() => setShowList((s) => !s)}
            aria-pressed={showList}
            className="rounded-control px-2 py-1 text-sm transition-colors hover:bg-white/10"
          >
            {t('장 목록')}
          </button>
        )}
        {notes !== undefined && (
          <button
            onClick={() => setShowNotes((s) => !s)}
            className="rounded-control px-2 py-1 text-sm transition-colors hover:bg-white/10"
          >
            {t('노트')} (N)
          </button>
        )}
        <button
          onClick={() => void toggleFullscreen()}
          aria-label={fullscreen ? t('전체 화면 끝내기') : t('전체 화면')}
          aria-pressed={fullscreen}
          className="rounded-control p-1.5 transition-colors hover:bg-white/10"
        >
          <Maximize size={16} />
        </button>
        <button
          onClick={close}
          aria-label={t('발표 끝내기')}
          className="rounded-control p-1.5 transition-colors hover:bg-white/10"
        >
          <X size={16} />
        </button>
      </div>
      <div className="flex min-h-0 flex-1">
        {outline && showList && (
          <nav
            aria-label={t('장 목록')}
            className="w-52 shrink-0 overflow-y-auto border-r border-white/10 py-2"
          >
            {outline.map((name, i) => (
              <button
                key={i}
                onClick={() => onIndex(i)}
                aria-current={i === index}
                aria-label={t('{n}번 장').replace('{n}', String(i + 1))}
                className={cn(
                  'flex w-full items-start gap-2 px-3 py-1.5 text-left text-sm leading-snug transition-colors',
                  i === index
                    ? 'bg-white/15 text-white'
                    : 'text-white/55 hover:bg-white/10 hover:text-white',
                )}
              >
                <span className="shrink-0 text-white/40 tabular-nums">{i + 1}</span>
                <span className="min-w-0 flex-1 line-clamp-2">{name || t('제목 없음')}</span>
              </button>
            ))}
          </nav>
        )}
        <div className="flex min-h-0 min-w-0 flex-1 items-center justify-center px-6 pb-4">{children}</div>
      </div>
      {notes !== undefined && showNotes && (
        <div className="max-h-40 overflow-y-auto border-t border-white/10 px-6 py-3 text-base leading-relaxed text-white/75">
          {notes}
        </div>
      )}
      <div className="flex items-center justify-center gap-2 pb-4 text-white/70">
        <button
          onClick={() => onIndex(Math.max(index - 1, 0))}
          disabled={index === 0}
          aria-label={t('이전 장')}
          className="rounded-control p-2 transition-colors hover:bg-white/10 disabled:opacity-30"
        >
          <ChevronLeft size={18} />
        </button>
        <span className="text-sm phone:hidden">{t('← →로 넘기고 Esc로 끝냅니다')}</span>
        <button
          onClick={() => onIndex(Math.min(index + 1, count - 1))}
          disabled={index >= count - 1}
          aria-label={t('다음 장')}
          className="rounded-control p-2 transition-colors hover:bg-white/10 disabled:opacity-30"
        >
          <ChevronRight size={18} />
        </button>
      </div>
    </div>,
    document.body,
  )
}

/** Full-screen presentation of a JSON deck. */
