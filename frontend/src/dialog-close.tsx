import { useState } from 'react'
import { X } from 'lucide-react'

export function showDialog(dialog: HTMLDialogElement | null) {
  if (!dialog) return
  dialog.showModal()
  // A native dialog otherwise focuses Close when it is the first control.
  if (dialog.querySelector('.close-control') === document.activeElement) {
    dialog.focus({ preventScroll: true })
  }
}

export function DialogClose({ close, label = 'Close', className = '', disabled }: {
  close: () => void, label?: string, className?: string, disabled?: boolean,
}) {
  // A dialog can open under a stationary cursor. Wait for real pointer movement.
  const [hovered, setHovered] = useState(false)
  return <button type="button" className={`icon-button close-control ${className}`.trim()}
    aria-label={label} title={label} disabled={disabled} onClick={close}
    data-hovered={hovered || undefined}
    onPointerMove={event => setHovered(event.pointerType !== 'touch')}
    onPointerLeave={() => setHovered(false)}>
    <X size={20} aria-hidden="true" />
  </button>
}
