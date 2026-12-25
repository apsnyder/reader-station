import { createContext } from 'react'

export const DisplayDates = createContext({
  timeZone: 'auto',
  listHourFormat: '24' as '12' | '24',
  formatDate: (timestamp: string) => new Date(timestamp).toLocaleString(),
})

// One representative region per common standard offset, with the UK as a seasonal option alongside UTC.
export const displayTimeZones = [
  ['UTC', 'UTC'],
  ['Pacific/Pago_Pago', 'Samoa Standard Time'],
  ['Pacific/Honolulu', 'Hawaii'],
  ['America/Anchorage', 'Alaska'],
  ['America/Los_Angeles', 'Pacific Time'],
  ['America/Denver', 'Mountain Time'],
  ['America/Chicago', 'Central Time'],
  ['America/New_York', 'Eastern Time'],
  ['America/Halifax', 'Atlantic Time'],
  ['America/St_Johns', 'Newfoundland'],
  ['America/Sao_Paulo', 'Brasília'],
  ['Atlantic/South_Georgia', 'South Georgia'],
  ['Atlantic/Azores', 'Azores'],
  ['Europe/London', 'United Kingdom'],
  ['Europe/Paris', 'Central Europe'],
  ['Europe/Athens', 'Eastern Europe'],
  ['Europe/Istanbul', 'Türkiye'],
  ['Asia/Tehran', 'Iran'],
  ['Asia/Dubai', 'Gulf Standard Time'],
  ['Asia/Kabul', 'Afghanistan'],
  ['Asia/Karachi', 'Pakistan'],
  ['Asia/Kolkata', 'India'],
  ['Asia/Kathmandu', 'Nepal'],
  ['Asia/Dhaka', 'Bangladesh'],
  ['Asia/Yangon', 'Myanmar'],
  ['Asia/Bangkok', 'Indochina'],
  ['Asia/Shanghai', 'China'],
  ['Asia/Tokyo', 'Japan'],
  ['Australia/Adelaide', 'Central Australia'],
  ['Australia/Sydney', 'Eastern Australia'],
  ['Pacific/Noumea', 'New Caledonia'],
  ['Pacific/Auckland', 'New Zealand'],
  ['Pacific/Tongatapu', 'Tonga'],
  ['Pacific/Kiritimati', 'Line Islands'],
] as const

export function validTimeZone(zone?: string) {
  if (!zone || zone === 'auto') return 'auto'
  try {
    new Intl.DateTimeFormat(undefined, { timeZone: zone })
    return zone
  } catch {
    return 'auto'
  }
}

export function timeZoneLabel(zone: string, name: string, date: Date) {
  const offset = new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: 'shortOffset' })
    .formatToParts(date).find(part => part.type === 'timeZoneName')?.value
  return `${name} (${offset === 'GMT' ? 'GMT+0' : offset})`
}
