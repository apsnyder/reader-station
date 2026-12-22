import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import type { RefObject } from 'react'
import type { components } from './api-schema'
import { api, requestError } from './client'

type ReaderPosition = components['schemas']['ReaderPosition']
type Position = Omit<ReaderPosition, 'revision'>

export function paragraphs(body: string) {
  return anchorBlocks(body.split(/\n[\t ]*\n+/).filter(text => text.trim()).map(text => ({text})))
}

export function createArticleAnchor() {
  const occurrences = new Map<string, number>()
  return (text: string) => {
    // The text fingerprint is independent of the viewport and inline formatting.
    let hash = 2166136261
    for (let i = 0; i < Math.min(text.length, 96); i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619)
    const fingerprint = (hash >>> 0).toString(16)
    const occurrence = occurrences.get(fingerprint) ?? 0
    occurrences.set(fingerprint, occurrence + 1)
    return `p-${fingerprint}-${occurrence}`
  }
}

export function anchorBlocks<T extends { text: string }>(blocks: T[]) {
  const anchor = createArticleAnchor()
  return blocks.map(block => ({ ...block, anchor: anchor(block.text) }))
}

function maximumScroll(element: HTMLElement) {
  return Math.max(0, element.scrollHeight - element.clientHeight)
}

function textNodes(block: HTMLElement) {
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT)
  const nodes: Text[] = []
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if ((node as Text).length) nodes.push(node as Text)
  }
  return nodes
}

function characterRect(nodes: Text[], index: number) {
  for (const node of nodes) {
    if (index >= node.length) {
      index -= node.length
      continue
    }
    const range = document.createRange()
    range.setStart(node, index)
    range.setEnd(node, index + 1)
    return range.getBoundingClientRect()
  }
}

export function capturePosition(scroller: HTMLElement): Position {
  const distance = maximumScroll(scroller)
  const fraction = distance ? Math.max(0, Math.min(1, scroller.scrollTop / distance)) : 0
  const top = scroller.getBoundingClientRect().top
  const block = [...scroller.querySelectorAll<HTMLElement>('[data-reader-anchor]')]
    .find(paragraph => paragraph.getBoundingClientRect().bottom > top)
  const nodes = block ? textNodes(block) : []
  if (!block || !nodes.length || block.getBoundingClientRect().top > top) {
    return { anchor: null, character_offset: 0, fraction }
  }
  let start = 0
  let end = nodes.reduce((length, node) => length + node.length, 0) - 1
  while (start < end) {
    const middle = Math.floor((start + end) / 2)
    if ((characterRect(nodes, middle)?.bottom ?? Infinity) <= top) start = middle + 1
    else end = middle
  }
  return { anchor: block.dataset.readerAnchor ?? null, character_offset: start, fraction }
}

export function positionText(scroller: HTMLElement, position: Position) {
  const block = position.anchor && scroller.querySelector<HTMLElement>(`[data-reader-anchor="${position.anchor}"]`)
  const text = block ? block.textContent ?? '' : ''
  const start = Math.max(0, Math.min(position.character_offset, text.length - 48))
  return text.slice(start, start + 72).trim()
}

export function restorePosition(scroller: HTMLElement, position: Position, nearbyText = '') {
  const block = position.anchor ? scroller.querySelector<HTMLElement>(`[data-reader-anchor="${position.anchor}"]`) : null
  const nodes = block ? textNodes(block) : []
  const length = nodes.reduce((total, node) => total + node.length, 0)
  let rect = characterRect(nodes, Math.min(position.character_offset, length - 1))
  if (!rect && nearbyText.length >= 24) {
    const matches = [...scroller.querySelectorAll<HTMLElement>('[data-reader-anchor]')]
      .map(element => ({ element, index: (element.textContent ?? '').indexOf(nearbyText) }))
      .filter(match => match.index >= 0)
    if (matches.length === 1) rect = characterRect(textNodes(matches[0].element), matches[0].index)
  }
  if (rect) {
    scroller.scrollTop += rect.top - scroller.getBoundingClientRect().top
  } else {
    scroller.scrollTop = position.fraction * maximumScroll(scroller)
  }
}

function samePosition(previous: ReaderPosition, next: Position) {
  if (previous.anchor || next.anchor) {
    return previous.anchor === next.anchor && previous.character_offset === next.character_offset
  }
  return Math.abs(previous.fraction - next.fraction) < 0.002
}

export function useReadingProgress(id: string, scroller: RefObject<HTMLDivElement | null>, onReaderScroll: () => void) {
  const baseline = useRef<number | null>(null)
  const [problem, setProblem] = useState('')
  const [positionLoaded, setPositionLoaded] = useState(false)
  const reportScroll = useEffectEvent(onReaderScroll)

  const restore = useCallback((position: Position) => {
    if (scroller.current) {
      restorePosition(scroller.current, position)
      baseline.current = scroller.current.scrollTop
    }
  }, [scroller])

  useEffect(() => {
    const element = scroller.current
    const dialog = element?.closest('dialog')
    if (!element) return
    const params = { path: { item_id: id } }
    const abort = new AbortController()
    let saved: ReaderPosition | undefined
    let pending: Position | undefined
    let timer: number | undefined
    let inFlight = false
    let obsolete = false
    let mounted = true
    let loaded = false
    let lastScrollTop = element.scrollTop

    function flush() {
      window.clearTimeout(timer)
      if (inFlight || obsolete || !saved || !pending) return
      const position = pending
      pending = undefined
      if (samePosition(saved, position)) return

      inFlight = true
      void api.PUT('/api/feed-items/{item_id}/progress', {
        params, body: { ...position, revision: saved.revision }, keepalive: true,
      }).then(result => {
        if (result.response.status === 409) {
          obsolete = true
          inFlight = false
          if (mounted) setProblem('Reading position changed elsewhere. Reopen Reader to resume there.')
          return
        }
        if (!result.data) throw requestError(result.error, 'Could not save your reading position.')
        saved = result.data
        if (mounted) setProblem('')
        inFlight = false
        flush()
      }).catch(error => {
        inFlight = false
        pending ??= position
        if (mounted) setProblem(error instanceof Error ? error.message : 'Could not save your reading position.')
      })
    }

    function scroll() {
      // Closing the native dialog can reset the scroll offset before React unmounts it.
      if (!loaded || (dialog && !dialog.open) || !element?.clientHeight) return
      const scrollTop = element.scrollTop
      if (baseline.current !== null && Math.abs(baseline.current - element.scrollTop) < 1) {
        baseline.current = null
        lastScrollTop = scrollTop
        return
      }
      baseline.current = null
      if (scrollTop !== lastScrollTop && element.scrollHeight > element.clientHeight) reportScroll()
      lastScrollTop = scrollTop
      if (!saved || obsolete) return
      pending = capturePosition(element)
      window.clearTimeout(timer)
      timer = window.setTimeout(flush, 350)
    }

    function onVisibilityChange() {
      if (document.visibilityState === 'hidden') flush()
    }

    element.addEventListener('scroll', scroll, { passive: true })
    document.addEventListener('visibilitychange', onVisibilityChange)
    window.addEventListener('pagehide', flush)

    void api.GET('/api/feed-items/{item_id}/progress', { params, signal: abort.signal }).then(result => {
      if (!mounted) return
      if (!result.response.ok) throw requestError(result.error, 'Could not load your reading position.')
      if (result.data) {
        restore(result.data)
        saved = result.data
      } else {
        saved = { anchor: null, character_offset: 0, fraction: 0, revision: 0 }
      }
    }).catch(error => {
      if (mounted) setProblem(error instanceof Error ? error.message : 'Could not load your reading position.')
    }).finally(() => {
      if (mounted) {
        loaded = true
        lastScrollTop = element.scrollTop
        setPositionLoaded(true)
      }
    })

    return () => {
      element.removeEventListener('scroll', scroll)
      document.removeEventListener('visibilitychange', onVisibilityChange)
      window.removeEventListener('pagehide', flush)
      mounted = false
      abort.abort()
      flush()
    }
  }, [id, scroller, restore])

  return { problem, positionLoaded, restore }
}
