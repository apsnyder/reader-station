import { useEffect, useRef } from 'react'
import { Coffee, Minus, Monitor, Moon, Plus, Sun } from 'lucide-react'
import type { components } from './api-schema'

type Preferences = components['schemas']['ReaderPreferences']

export const readerThemes = [
  { value: null, label: 'App appearance', Icon: Monitor },
  { value: 'light', label: 'Light', Icon: Sun },
  { value: 'dark', label: 'Dark', Icon: Moon },
  { value: 'sepia', label: 'Sepia', Icon: Coffee },
] as const

export function useReaderMenu() {
  const menu = useRef<HTMLDetailsElement>(null)
  const button = useRef<HTMLElement>(null)

  useEffect(() => {
    function dismiss(event: PointerEvent) {
      if (menu.current?.open && event.target instanceof Node && !menu.current.contains(event.target)) {
        menu.current.open = false
      }
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== 'Escape' || !menu.current?.open) return
      event.preventDefault()
      event.stopPropagation()
      menu.current.open = false
      button.current?.focus()
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('keydown', escape, true)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('keydown', escape, true)
    }
  }, [])

  return { menu, button }
}

export function ReaderFormatting({ appearance, fontSize, disabled, setSize, setTheme }: {
  appearance: Preferences, fontSize: number, disabled: boolean,
  setSize: (size: number) => void, setTheme: (theme: Preferences['theme']) => void,
}) {
  const { menu, button } = useReaderMenu()

  return <details className="reader-formatting" ref={menu}>
    <summary className="icon-button" ref={button} title="Reader formatting" aria-label="Reader formatting">
      <span aria-hidden="true">Aa</span>
    </summary>
    <div className="reader-formatting-menu">
      <div className="reader-size">
        <span>Size</span>
        <div className="reader-size-controls" role="group" aria-label="Type size">
          <button className="secondary" type="button" aria-label="Decrease type size" disabled={disabled || fontSize <= 14}
            onClick={() => setSize(Math.max(14, fontSize - 2))}><Minus size={16} aria-hidden="true" /></button>
          <output aria-label="Current type size">{fontSize}</output>
          <button className="secondary" type="button" aria-label="Increase type size" disabled={disabled || fontSize >= 32}
            onClick={() => setSize(Math.min(32, fontSize + 2))}><Plus size={16} aria-hidden="true" /></button>
        </div>
      </div>
      <div className="reader-theme" role="group" aria-label="Reader theme">
        <span>Theme</span>
        <div className="reader-theme-buttons">
          {readerThemes.map(({ value, label, Icon }) => <button key={label} className="secondary" type="button"
            aria-label={label} title={label} aria-pressed={appearance.theme === value} disabled={disabled}
            onClick={() => setTheme(value)}>
            <Icon size={16} aria-hidden="true" />
          </button>)}
        </div>
      </div>
    </div>
  </details>
}
