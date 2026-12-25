import { useContext, useMemo, useSyncExternalStore } from 'react'
import { DisplayDates } from './display-time-zones'

function subscribeToDay(callback: () => void) {
  // Check at the next minute boundary and when returning to a sleeping tab.
  let timer: number
  function schedule() {
    timer = window.setTimeout(() => {
      callback()
      schedule()
    }, 60_000 - Date.now() % 60_000)
  }
  schedule()
  document.addEventListener('visibilitychange', callback)
  return () => {
    window.clearTimeout(timer)
    document.removeEventListener('visibilitychange', callback)
  }
}

export function useListDates() {
  const { timeZone: zone, listHourFormat, formatDate } = useContext(DisplayDates)
  const timeZone = zone === 'auto' ? undefined : zone
  const calendar = useMemo(() => {
    const formatter = new Intl.DateTimeFormat('en-US', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' })
    return (date?: Date) => {
      const parts = Object.fromEntries(formatter.formatToParts(date).map(part => [part.type, part.value]))
      return `${parts.year}-${parts.month}-${parts.day}`
    }
  }, [timeZone])
  const today = useSyncExternalStore(subscribeToDay, calendar)
  return useMemo(() => {
    // Subtract a calendar day, even when the display zone just changed daylight saving time.
    const previous = new Date(today)
    previous.setUTCDate(previous.getUTCDate() - 1)
    const yesterday = previous.toISOString().slice(0, 10)
    const clock = new Intl.DateTimeFormat('en-US', { timeZone, hourCycle: listHourFormat === '12' ? 'h12' : 'h23',
      hour: '2-digit', minute: '2-digit' })
    const date = new Intl.DateTimeFormat('en-US', { timeZone, month: 'short', day: 'numeric' })
    const fullDate = new Intl.DateTimeFormat('en-US', { timeZone, month: 'short', day: 'numeric', year: 'numeric' })
    const year = today.slice(0, 4)
    return {
      filter: { published_on: today, time_zone: clock.resolvedOptions().timeZone },
      render(timestamp: string) {
        const instant = new Date(timestamp)
        const day = calendar(instant)
        const label = day.slice(0, 4) < year ? `${fullDate.format(instant)} at`
          : day === today ? 'Today' : day === yesterday ? 'Yesterday' : `${date.format(instant)} at`
        return <time className="list-date" dateTime={timestamp} title={formatDate(timestamp)}>
          {label} {clock.format(instant)}
        </time>
      },
    }
  }, [today, calendar, timeZone, listHourFormat, formatDate])
}
