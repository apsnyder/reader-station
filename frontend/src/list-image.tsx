import { useState } from 'react'
import type { ReactNode } from 'react'

export function imageUrl(value: string | null | undefined) {
  if (!value) return undefined
  try {
    const url = new URL(value)
    if (url.protocol === 'https:' && !url.port && !url.username && !url.password &&
        /\.[a-z][a-z0-9-]*\.?$/i.test(url.hostname) &&
        !/\.(localhost|local|internal|test|invalid|onion|lan|home|corp)\.?$/i.test(url.hostname)) {
      return url
    }
  } catch {
    // Imported links may lack a usable image origin.
  }
  return undefined
}

export function articleImageUrl(value: string | null | undefined) {
  if (value && /^\/api\/feed-items\/[0-9a-f-]{36}\/images\/[0-9a-f-]{36}$/.test(value)) return value
  return imageUrl(value)?.href
}

function favicon(site: string | null | undefined) {
  const origin = imageUrl(site)?.origin
  return origin ? new URL('/favicon.ico', origin).href : undefined
}

type IconProps = { site?: string | null, faviconUrl?: string | null, children?: ReactNode }

function iconSources(site: IconProps['site'], faviconUrl: IconProps['faviconUrl']) {
  const icons = new Set([imageUrl(faviconUrl)?.href, favicon(site)])
  return [...icons].filter((url): url is string => !!url)
}

export function SiteIcon({ site, faviconUrl, children }: IconProps) {
  const icons = iconSources(site, faviconUrl)
  return <ImagePreview key={JSON.stringify(icons)} sources={icons} className="site-icon">{children}</ImagePreview>
}

export function ListImage({ thumbnail }: { thumbnail?: string | null }) {
  const photo = articleImageUrl(thumbnail)
  return photo ? <ImagePreview key={photo} sources={[photo]} className="list-photo" /> : null
}

function ImagePreview({ sources, className, children }: {
  sources: string[], className: string, children?: ReactNode,
}) {
  const [failed, setFailed] = useState(0)
  const src = sources[failed]
  if (!src && !children) return null
  return <span className={className} aria-hidden="true">
    {src ? <img key={src} src={src} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer"
      onError={() => setFailed(failed + 1)} /> : children}
  </span>
}
