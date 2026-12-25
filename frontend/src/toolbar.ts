// Filters, tabs, and links can wrap. Keep sticky headings and scroll targets
// clear of the toolbar at its actual height.
export function observeControls(controls: HTMLElement | null) {
  if (!controls) return
  const observer = new ResizeObserver(([entry]) => {
    controls.parentElement?.style.setProperty('--controls-height', `${entry.borderBoxSize[0].blockSize}px`)
  })
  observer.observe(controls, { box: 'border-box' })
  return () => observer.disconnect()
}
