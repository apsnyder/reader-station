import { useId, useRef, useState } from 'react'
import { Search } from 'lucide-react'
import { DialogClose } from './dialog-close'

export function ToolbarSearch({ label, value, onChange, maxLength }: {
  label: string, value: string, onChange: (value: string) => void, maxLength?: number,
}) {
  const [expanded, setExpanded] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const id = useId()

  function update(text: string) {
    if (value !== text) window.scrollTo(0, 0)
    onChange(text)
  }

  function close() {
    update('')
    setExpanded(false)
    // The inline field takes the trigger's place until the toolbar renders again.
    requestAnimationFrame(() => trigger.current?.focus({ preventScroll: true }))
  }

  return <>
    <button type="button" className="secondary search-toggle" title={label} aria-label={label}
      ref={trigger} aria-expanded={expanded} aria-controls={expanded ? id : undefined}
      onClick={() => expanded ? close() : setExpanded(true)}>
      <Search size={18} aria-hidden="true" />
    </button>
    {expanded && <div className="toolbar-search" role="search" id={id} onKeyDown={event => {
      if (event.key !== 'Escape' || event.nativeEvent.isComposing) return
      event.preventDefault()
      event.stopPropagation()
      close()
    }}>
      <Search size={17} aria-hidden="true" />
      <input autoFocus type="search" aria-label={label} placeholder={label} value={value}
        maxLength={maxLength} onChange={event => update(event.target.value)} />
      <DialogClose label="Close search" close={close} />
    </div>}
  </>
}
