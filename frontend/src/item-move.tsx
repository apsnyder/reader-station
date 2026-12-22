import { useEffect, useRef, useState, type HTMLAttributes, type PointerEvent } from 'react'
import { GripVertical } from 'lucide-react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, requestError } from './client'
import { rememberLibraryAssignments } from './library-offline'

type Kind = 'bookmarks' | 'read-later'

export function useMoveItem(kind: Kind) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, folder }: { id: string, folder: string | null }) => {
      const result = await api.PATCH('/api/organization/{kind}/items/{item_id}', {
        params: { path: { kind, item_id: id } }, body: { folder_id: folder },
      })
      if (!result.data) throw requestError(result.error, 'Could not move the item.')
      if (kind === 'read-later') await rememberLibraryAssignments([{ id, ...result.data }])
      return result.data.folder_id
    },
    onSuccess: () => { void client.invalidateQueries({ queryKey: [kind === 'bookmarks' ? 'bookmarks' : 'library'] }) },
  })
}

type Item = { id: string, folder_id?: string | null }

export function useItemDrag(kind: Kind, customFolder?: string) {
  const move = useMoveItem(kind)
  const client = useQueryClient()
  const reorder = useMutation({
    mutationFn: async ({ id, target, after }: { id: string, target: string, after: boolean }) => {
      if (!customFolder) return
      const body = { folder_id: customFolder, target_id: target, after }
      const result = kind === 'bookmarks'
        ? await api.PUT('/api/bookmarks/{bookmark_id}/position', { params: { path: { bookmark_id: id } }, body })
        : await api.PUT('/api/library/{item_id}/folder-position', { params: { path: { item_id: id } }, body })
      if (!result.response.ok) throw requestError(result.error, 'Could not reorder the items.')
    },
    onSuccess: () => client.invalidateQueries({ queryKey: [kind === 'bookmarks' ? 'bookmarks' : 'library'] }),
  })
  const busy = move.isPending || reorder.isPending
  const start = useRef<{ x: number, y: number, pointer: number, grip: boolean } | null>(null)
  const target = useRef<HTMLElement | null>(null)
  const dragged = useRef(false)
  const [dragging, setDragging] = useState(false)
  const scrollFrame = useRef(0)

  function clear() {
    cancelAnimationFrame(scrollFrame.current)
    setDragging(false)
    start.current = null
    target.current?.removeAttribute('data-drop')
    target.current = null
  }
  useEffect(() => clear, [])

  function destination(event: PointerEvent, item: Item) {
    const hit = document.elementFromPoint(event.clientX, event.clientY)
    const link = hit?.closest<HTMLElement>('[data-item-folder]')
    if (link && link.dataset.itemFolder !== (item.folder_id ?? '')) return { node: link, drop: 'true' }
    const row = start.current?.grip && hit?.closest<HTMLElement>('[data-order-id]')
    if (!row || row.dataset.orderId === item.id) return null
    const rect = row.getBoundingClientRect()
    const center = rect.top + rect.height / 2
    const before = Math.abs(event.clientY - center) < 5 && start.current
      ? event.clientY < start.current.y : event.clientY < center
    return { node: row, drop: before ? 'before' : 'after' }
  }

  function highlight(event: PointerEvent, item: Item) {
    const next = destination(event, item)
    if (target.current === next?.node && target.current?.dataset.drop === next?.drop) return
    target.current?.removeAttribute('data-drop')
    if (next) next.node.dataset.drop = next.drop
    target.current = next?.node ?? null
  }

  function handlers(item: Item, grip = false): HTMLAttributes<HTMLElement> {
    return {
      onDragStart(event) { event.preventDefault() },
      onPointerDown(event) {
        dragged.current = false
        if (event.button !== 0 || busy || !(event.target instanceof Element)) return
        if (!grip && (event.pointerType !== 'mouse' || event.target.closest('button'))) return
        // A handle inside a draggable table row owns the entire pointer gesture.
        if (grip) event.stopPropagation()
        start.current = { x: event.clientX, y: event.clientY, pointer: event.pointerId, grip }
        const handle = grip ? event.currentTarget : event.target
        handle.setPointerCapture(event.pointerId)
      },
      onPointerMove(event) {
        const origin = start.current
        if (!origin || origin.pointer !== event.pointerId) return
        if (!dragged.current && Math.hypot(event.clientX - origin.x, event.clientY - origin.y) < 6) return
        if (grip) event.stopPropagation()
        if (!dragged.current && grip) setDragging(true)
        dragged.current = true
        highlight(event, item)
        if (!grip) return
        cancelAnimationFrame(scrollFrame.current)
        const speed = event.clientY < 100 ? -9 : event.clientY > window.innerHeight - 40 ? 9 : 0
        if (!speed) return
        function scroll() {
          const previous = window.scrollY
          window.scrollBy(0, speed)
          if (previous === window.scrollY) return
          highlight(event, item)
          scrollFrame.current = requestAnimationFrame(scroll)
        }
        scrollFrame.current = requestAnimationFrame(scroll)
      },
      onPointerUp(event) {
        if (start.current?.pointer !== event.pointerId) return
        const next = destination(event, item)
        clear()
        if (!next || !dragged.current) return
        const { orderId, itemFolder } = next.node.dataset
        if (orderId) {
          if (customFolder) reorder.mutate({ id: item.id, target: orderId, after: next.drop === 'after' })
        } else if (itemFolder !== undefined) move.mutate({ id: item.id, folder: itemFolder || null })
      },
      onLostPointerCapture: clear,
      onClickCapture(event) {
        if (dragged.current && event.detail) {
          event.preventDefault()
          event.stopPropagation()
        }
        dragged.current = false
      },
    }
  }

  function handle(item: Item & { title: string }, previous?: Item, next?: Item) {
    if (!customFolder) return null
    return <button type="button" className="folder-tree-grip" {...handlers(item, true)}
      aria-label={`Reorder ${item.title}`} title="Drag or use the up and down arrow keys to reorder"
      aria-disabled={busy} onKeyDown={event => {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
        event.preventDefault()
        const after = event.key === 'ArrowDown'
        const target = after ? next : previous
        if (target && !busy) reorder.mutate({ id: item.id, target: target.id, after })
      }}><GripVertical size={16} aria-hidden="true" /></button>
  }

  return { handlers, handle, busy, dragging, error: move.error ?? reorder.error }
}
