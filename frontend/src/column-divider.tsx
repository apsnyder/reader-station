import { useLayoutEffect, useRef, useState } from 'react'

type DividerProps =
  | { kind: 'sidebar', value: number | null, save: (pixels: number | null) => void }
  | { kind: 'reader', value: number, save: (percent: number) => void }

export function ColumnDivider(props: DividerProps) {
  const handle = useRef<HTMLDivElement>(null)
  const [available, setAvailable] = useState(0)
  const [drag, setDrag] = useState<number>()
  const sidebar = props.kind === 'sidebar'
  const property = sidebar ? '--sidebar-width' : '--feed-list-width'
  const unit = sidebar ? 'px' : '%'
  const name = sidebar ? 'sidebar' : 'article list'
  const step = sidebar ? 10 : 1

  // Clamp only the rendered size so temporarily narrowing the window preserves the preference.
  const minimum = sidebar ? 200 : Math.min(52, Math.max(32, Math.ceil(360 / available * 100)))
  const maximum = sidebar ? Math.max(200, Math.min(400, Math.floor(available / 3))) : 52
  const clamp = (value: number) => Math.min(maximum, Math.max(minimum, Math.round(value)))
  const width = clamp(drag ?? props.value ?? Math.min(244, available * 0.17))

  useLayoutEffect(() => {
    const workspace = handle.current!.parentElement!
    const measure = () => setAvailable(workspace.clientWidth)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(workspace)
    return () => {
      observer.disconnect()
      workspace.style.removeProperty(property)
    }
  }, [property])

  useLayoutEffect(() => {
    if (!available) return
    const workspace = handle.current!.parentElement!
    const selected = workspace.querySelector('.article-open[aria-current]')
    const top = selected?.getBoundingClientRect().top
    workspace.style.setProperty(property, `${width}${unit}`)
    if (selected && top !== undefined && top >= 0 && top < window.innerHeight) {
      window.scrollBy(0, selected.getBoundingClientRect().top - top)
    }
  }, [available, property, width, unit])

  function save(next: number) {
    if (next !== props.value) props.save(next)
  }

  function reset() {
    if (props.kind === 'sidebar') props.save(null)
    else save(39)
  }

  return <div ref={handle} className={`column-divider ${props.kind}-divider`} tabIndex={0} role="separator"
    aria-label={sidebar ? 'Sidebar width' : 'Article list width'} aria-orientation="vertical"
    aria-controls={sidebar ? 'workspace-navigation' : 'feed-timeline'}
    aria-valuemin={minimum} aria-valuemax={maximum} aria-valuenow={width} aria-valuetext={`${width}${unit}`}
    title={`Drag or use the arrow keys to resize the ${name}. Double-click to reset.`}
    onPointerDown={event => {
      if (!event.isPrimary || event.button !== 0) return
      // Pointer capture alone still lets the browser start a text selection.
      event.preventDefault()
      event.currentTarget.focus({ preventScroll: true })
      event.currentTarget.setPointerCapture(event.pointerId)
    }}
    onPointerMove={event => {
      if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
      const rect = event.currentTarget.parentElement!.getBoundingClientRect()
      const pixels = event.clientX - rect.left
      setDrag(clamp(sidebar ? pixels : pixels / rect.width * 100))
    }}
    onPointerUp={event => {
      if (event.currentTarget.hasPointerCapture(event.pointerId) && drag !== undefined) save(width)
    }}
    onLostPointerCapture={() => setDrag(undefined)}
    onDoubleClick={reset}
    onKeyDown={event => {
      if (event.key === 'ArrowLeft') save(clamp(width - step))
      else if (event.key === 'ArrowRight') save(clamp(width + step))
      else if (event.key === 'Home') save(minimum)
      else if (event.key === 'End') save(maximum)
      else if (event.key === 'Enter') reset()
      else return
      event.preventDefault()
    }} />
}
