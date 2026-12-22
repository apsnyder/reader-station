import { useEffect, useRef, type ReactNode } from 'react'
import { useSearchParams } from 'react-router'
import { ListFilter } from 'lucide-react'
import type { components } from './api-schema'
import { TagOptions, selectedTagIds } from './organization'

export function FilterMenu({ tags, active, title = 'Filter and sort', children }: {
  tags: components['schemas']['TagView'][], active: boolean, title?: string, children: ReactNode,
}) {
  const [params, setParams] = useSearchParams()
  const selected = selectedTagIds(params)
  const controls = useRef<HTMLDetailsElement>(null)
  const trigger = useRef<HTMLElement>(null)
  useEffect(() => {
    function dismiss(event: PointerEvent) {
      if (controls.current?.open && event.target instanceof Node && !controls.current.contains(event.target)) {
        controls.current.open = false
      }
    }
    document.addEventListener('pointerdown', dismiss)
    return () => document.removeEventListener('pointerdown', dismiss)
  }, [])

  return <details className="filter-sort" ref={controls} onKeyDown={event => {
    if (event.key === 'Escape' && controls.current?.open) {
      controls.current.open = false
      trigger.current?.focus()
    }
  }}>
    <summary className="secondary" ref={trigger} aria-label="Filter and sort"
      title={title} data-active={active || selected.length > 0}>
      <ListFilter size={18} aria-hidden="true" />
    </summary>
    <div className="filter-sort-panel">
      {children}
      <TagOptions tags={tags} selected={selected} change={ids => {
        const next = new URLSearchParams(params)
        if (ids.length && next.get('list') === 'archive') next.delete('list')
        next.delete('tag')
        for (const id of ids) next.append('tag', id)
        setParams(next)
      }}>
        {!tags.length && <span className="empty-tags">No tags yet.</span>}
      </TagOptions>
    </div>
  </details>
}
