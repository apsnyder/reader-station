import { useState } from 'react'
import { Check, Monitor, Moon, Rows2, Rows3, Rows4, Sun, type LucideIcon } from 'lucide-react'
import { NavLink, Outlet } from 'react-router'
import { WorkspaceMenuButton } from './sidebar'
import { observeControls } from './toolbar'
import { readerThemes } from './reader-formatting'
import { defaultReaderPreferences, readerFontSizes, useReaderPreferences, useSaveReaderPreferences } from './reader-preferences'
import { device, type useDisplaySettings } from './display-preferences'
import { displayTimeZones, timeZoneLabel } from './display-time-zones'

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
const lineCounts = ['0', '1', '2', '3', '4', '5'] as const
export type FeedDisplay = Pick<ReturnType<typeof useDisplaySettings>,
  'timeZone' | 'previewLines' | 'showImages' | 'formatDate' | 'markAsRead' |
  'readerLayout' | 'feedListPercent' | 'widthError' | 'change'>

export function SettingsPage({ signedIn = true }: { signedIn?: boolean }) {
  return <section className="workspace-section settings-page" aria-labelledby="settings-title">
    <header className="workspace-section-header" ref={observeControls}>
      <div className="workspace-section-title">
        <WorkspaceMenuButton />
        <h1 id="settings-title" className="workspace-title">Settings</h1>
      </div>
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
    <p className="display-profile" role="status">{signedIn
      ? settings.saving ? 'Saving…' : `Settings sync across your ${device} browsers.`
      : 'Sign in to save these settings.'}</p>
    {settings.error && <p className="error" role="alert">{settings.error.message}</p>}
    <DisplayChoices name="theme" label="Appearance" options={themes} selected={settings.theme} onChange={theme => settings.change({ theme })} />
    <DisplayChoices name="density" label="Layout Density" options={densities} selected={settings.density} onChange={density => settings.change({ density })} />
    <div className="settings-options">
      <label>Start page
        <select value={settings.startPage} onChange={event => settings.change({ start_page: event.target.value as typeof settings.startPage })}>
          <option value="bookmarks">Bookmarks</option>
          <option value="feeds">Feeds</option>
          <option value="read-later">Read Later</option>
        </select>
      </label>
      <label>Reader layout
        <select value={settings.readerLayout} onChange={event => settings.change({ reader_layout: event.target.value as typeof settings.readerLayout })}>
          <option value="popup">Pop-up</option>
          <option value="column" title="Use a third column when space allows and a pop-up on narrow screens">Auto</option>
        </select>
      </label>
      <label>Time zone
        <select value={settings.timeZone} onChange={event => settings.change({ time_zone: event.target.value })}>
          <option value="auto">Device</option>
          {zoneOptions.entries.map(({ zone, label }) => <option key={zone} value={zone}>{label}</option>)}
          {customZone && <option value={settings.timeZone}>
            {timeZoneLabel(settings.timeZone, settings.timeZone.replaceAll('_', ' '), zoneOptions.date)}
          </option>}
        </select>
      </label>
      <label>Time format
        <select value={settings.hourFormat} onChange={event => settings.change({ hour_format: event.target.value as typeof settings.hourFormat })}>
          <option value="12">12-hour</option>
          <option value="24">24-hour</option>
        </select>
      </label>
      <label>Article preview lines
        <select value={settings.previewLines} onChange={event => settings.change({ preview_lines: Number(event.target.value) })}>
          {lineCounts.map(lines => <option key={lines} value={lines}>{lines === '0' ? 'None' : lines}</option>)}
        </select>
      </label>
      <label>Mark articles as read
        <select value={settings.markAsRead} onChange={event => settings.change({ mark_as_read: event.target.value as typeof settings.markAsRead })}>
          <option value="manual">Manually</option>
          <option value="open">After opening</option>
          <option value="scroll">After scrolling in Reader</option>
        </select>
      </label>
      <label className="settings-images">
        <input type="checkbox" checked={settings.showImages}
          onChange={event => settings.change({ show_images: event.target.checked })} />
        <span>Show images in article lists<small>Load thumbnails and favicons in feed timelines.</small></span>
      </label>
      <label className="settings-images">
        <input type="checkbox" checked={settings.showUnreadCounts}
          onChange={event => settings.change({ show_unread_counts: event.target.checked })} />
        <span>Show unread counts in the Feeds sidebar<small>Folder totals include subscriptions in all subfolders.</small></span>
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
