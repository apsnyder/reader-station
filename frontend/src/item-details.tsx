import { useContext } from 'react'
import { ArrowUpRight } from 'lucide-react'
import { DisplayDates } from './display-time-zones'

export function ItemURL({ url, label = 'URL' }: { url: string, label?: string }) {
  return <div className="saved-item-url">
    <span>{label}</span>
    <a href={url} title={url} target="_blank" rel="noopener noreferrer">
      <span>{url}</span><ArrowUpRight size={14} aria-hidden="true" />
    </a>
  </div>
}

export function DateAdded({ value }: { value: string }) {
  const { timeZone } = useContext(DisplayDates)
  const date = new Date(value).toLocaleDateString(undefined, {
    dateStyle: 'medium', timeZone: timeZone === 'auto' ? undefined : timeZone,
  })
  return <div><dt>Date added</dt><dd><time dateTime={value}>{date}</time></dd></div>
}
