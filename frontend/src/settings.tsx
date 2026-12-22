import { useEffect, useMemo, useState } from 'react'
import { Check, Monitor, Moon, Rows2, Rows3, Rows4, Sun, type LucideIcon } from 'lucide-react'
import { NavLink, Outlet } from 'react-router'
import { readerThemes } from './reader-formatting'
import { defaultReaderPreferences, readerFontSizes, useReaderPreferences, useSaveReaderPreferences } from './reader-preferences'
import { displayTimeZones, savedTimeZone, timeZoneLabel } from './display-time-zones'

const themes = [
  { name: 'Light', value: 'light', Icon: Sun },
  { name: 'Dark', value: 'dark', Icon: Moon },
  { name: 'System', value: 'system', Icon: Monitor },
] as const
const densities = [
  { name: 'Compact', value: 'compact', Icon: Rows4 },
  { name: 'Comfortable', value: 'comfortable', Icon: Rows3 },
  { name: 'Spacious', value: 'spacious', Icon: Rows2 },
] as const
const startPages = ['feeds', 'bookmarks', 'read-later'] as const

type StartPage = typeof startPages[number]
const readerLayouts = ['popup', 'column'] as const
const lineCounts = ['0', '1', '2', '3', '4', '5'] as const
const imageOptions = ['hide', 'show'] as const
const hourFormats = ['12', '24'] as const
const markAsReadOptions = ['manual', 'open', 'scroll'] as const
export type FeedDisplay = {
  timeZone: string
  previewLines: number
  showImages: boolean
  formatDate: (timestamp: string) => string
  markAsRead: typeof markAsReadOptions[number]
}

function savedOption<T extends string>(name: string, options: readonly T[], fallback: T): T {
  const saved = localStorage.getItem(`reader-station.${name}`)
  return options.find(option => option === saved) ?? fallback
}

export function useDisplaySettings() {
  const [theme, setTheme] = useState(() => savedOption('theme', themes.map(({ value }) => value), 'system'))
  const [density, setDensity] = useState(() => savedOption('density', densities.map(({ value }) => value), 'comfortable'))
  const [startPage, setStartPage] = useState(() => savedOption('start-page', startPages, 'bookmarks'))
  const [readerLayout, setReaderLayout] = useState(() => savedOption('reader-layout', readerLayouts, 'popup'))
  const [previewLines, setPreviewLines] = useState(() => savedOption('preview-lines', lineCounts, '2'))
  const [images, setImages] = useState(() => savedOption('list-images', imageOptions, 'hide'))
  const [timeZone, setTimeZone] = useState(savedTimeZone)
  const [hourFormat, setHourFormat] = useState(() => savedOption('hour-format', hourFormats,
    new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).resolvedOptions().hour12 ? '12' : '24'))
  const [markAsRead, setMarkAsRead] = useState(() => savedOption('mark-as-read', markAsReadOptions, 'manual'))
  const formatDate = useMemo(() => {
    const formatter = new Intl.DateTimeFormat(undefined, {
      dateStyle: 'medium', timeStyle: 'short', timeZone: timeZone === 'auto' ? undefined : timeZone,
      hourCycle: hourFormat === '24' ? 'h23' : 'h12',
    })
    return (timestamp: string) => formatter.format(new Date(timestamp))
  }, [timeZone, hourFormat])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('reader-station.theme', theme)
  }, [theme])
  useEffect(() => {
    document.documentElement.dataset.density = density
    localStorage.setItem('reader-station.density', density)
  }, [density])
  useEffect(() => {
    localStorage.setItem('reader-station.start-page', startPage)
  }, [startPage])
  useEffect(() => {
    localStorage.setItem('reader-station.reader-layout', readerLayout)
    localStorage.setItem('reader-station.preview-lines', previewLines)
    localStorage.setItem('reader-station.list-images', images)
  }, [readerLayout, previewLines, images])
  useEffect(() => {
    localStorage.setItem('reader-station.time-zone', timeZone)
    localStorage.setItem('reader-station.hour-format', hourFormat)
    localStorage.setItem('reader-station.mark-as-read', markAsRead)
  }, [timeZone, hourFormat, markAsRead])

  return { theme, setTheme, density, setDensity, startPage, setStartPage,
    readerLayout, setReaderLayout, previewLines, setPreviewLines, images, setImages,
    timeZone, setTimeZone, hourFormat, setHourFormat, markAsRead, setMarkAsRead, formatDate }
}

export function SettingsPage({ signedIn = true }: { signedIn?: boolean }) {
  return <section className="workspace-section settings-page" aria-labelledby="settings-title">
    <header className="workspace-section-header">
      <h1 id="settings-title" className="workspace-title">Settings</h1>
      <nav className="settings-tabs" aria-label="Settings">
        <NavLink end to="/settings">Display</NavLink>
        {signedIn && <>
          <NavLink to="/settings/keys">Application Keys</NavLink>
          <NavLink to="/settings/user">User</NavLink>
        </>}
      </nav>
    </header>
    <Outlet />
  </section>
}

function DisplayChoices<T extends string>({ name, label, options, selected, onChange }: {
  name: string, label: string, options: readonly { name: string, value: T, Icon: LucideIcon }[],
  selected: T, onChange: (value: T) => void,
}) {
  return <fieldset className="settings-fieldset">
    <legend>{label}</legend>
    <div className="settings-choices">
      {options.map(({ name: text, value, Icon }) => (
        <label className="settings-choice" key={value}>
          <input type="radio" name={name} value={value} checked={selected === value}
            onChange={() => onChange(value)} />
          <Icon size={16} aria-hidden="true" />
          <span>{text}</span>
          {selected === value && <Check className="settings-choice-check" size={14} aria-hidden="true" />}
        </label>
      ))}
    </div>
  </fieldset>
}

export function DisplaySettings({ settings, signedIn = true }: {
  settings: ReturnType<typeof useDisplaySettings>, signedIn?: boolean,
}) {
  const preferences = useReaderPreferences(signedIn)
  const savePreferences = useSaveReaderPreferences()
  const appearance = preferences.data ?? defaultReaderPreferences
  const appearanceDisabled = !preferences.data || savePreferences.isPending
  const [zoneOptions] = useState(() => {
    const date = new Date()
    return {
      date,
      entries: displayTimeZones.map(([zone, name]) => ({ zone, label: timeZoneLabel(zone, name, date) })),
    }
  })
  const customZone = settings.timeZone !== 'auto' && !displayTimeZones.some(([zone]) => zone === settings.timeZone)
  return <section className="display-settings" aria-label="Display settings">
    <DisplayChoices name="theme" label="Appearance" options={themes} selected={settings.theme} onChange={settings.setTheme} />
    <DisplayChoices name="density" label="Layout Density" options={densities} selected={settings.density} onChange={settings.setDensity} />
    <div className="settings-options">
      <label>Start page
        <select value={settings.startPage} onChange={event => settings.setStartPage(event.target.value as StartPage)}>
          <option value="bookmarks">Bookmarks</option>
          <option value="feeds">Feeds</option>
          <option value="read-later">Read Later</option>
        </select>
      </label>
      <label>Reader layout
        <select value={settings.readerLayout} onChange={event => settings.setReaderLayout(event.target.value as typeof settings.readerLayout)}>
          <option value="popup">Pop-up</option>
          <option value="column">Right column</option>
        </select>
      </label>
      <label>Time zone
        <select value={settings.timeZone} onChange={event => settings.setTimeZone(event.target.value)}>
          <option value="auto">Device</option>
          {zoneOptions.entries.map(({ zone, label }) => <option key={zone} value={zone}>{label}</option>)}
          {customZone && <option value={settings.timeZone}>
            {timeZoneLabel(settings.timeZone, settings.timeZone.replaceAll('_', ' '), zoneOptions.date)}
          </option>}
        </select>
      </label>
      <label>Time format
        <select value={settings.hourFormat} onChange={event => settings.setHourFormat(event.target.value as typeof settings.hourFormat)}>
          <option value="12">12-hour</option>
          <option value="24">24-hour</option>
        </select>
      </label>
      <label>Article preview lines
        <select value={settings.previewLines} onChange={event => settings.setPreviewLines(event.target.value as typeof settings.previewLines)}>
          {lineCounts.map(lines => <option key={lines} value={lines}>{lines === '0' ? 'None' : lines}</option>)}
        </select>
      </label>
      <label>Mark articles as read
        <select value={settings.markAsRead} onChange={event => settings.setMarkAsRead(event.target.value as typeof settings.markAsRead)}>
          <option value="manual">Manually</option>
          <option value="open">After opening</option>
          <option value="scroll">After scrolling in Reader</option>
        </select>
      </label>
      <label className="settings-images">
        <input type="checkbox" checked={settings.images === 'show'}
          onChange={event => settings.setImages(event.target.checked ? 'show' : 'hide')} />
        <span>Show images in article lists<small>Load thumbnails and favicons in feed timelines.</small></span>
      </label>
      {signedIn && <><label>Default text size
        <select disabled={appearanceDisabled} value={appearance.font_size ?? 18}
          onChange={event => savePreferences.mutate({ font_size: Number(event.target.value) })}>
          {readerFontSizes.map(size => <option key={size} value={size}>{size} px</option>)}
        </select>
      </label>
      <label>Default article theme
        <select disabled={appearanceDisabled} value={appearance.theme ?? ''} onChange={event => {
          const theme = readerThemes.find(({ value }) => (value ?? '') === event.target.value)
          if (theme) savePreferences.mutate({ theme: theme.value })
        }}>
          {readerThemes.map(({ value, label }) => <option key={label} value={value ?? ''}>{label}</option>)}
        </select>
      </label></>}
    </div>
    {signedIn && preferences.isPending && <p role="status">Loading article preferences…</p>}
    {(preferences.error || savePreferences.error) &&
      <p className="error" role="alert">{(savePreferences.error ?? preferences.error)?.message}</p>}
  </section>
}
