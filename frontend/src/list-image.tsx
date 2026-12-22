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

export function SiteIcon({ site, children }: { site?: string | null, children: ReactNode }) {
  const icon = favicon(site)
  return <ImagePreview key={icon} icon={icon} iconClass="site-icon">{children}</ImagePreview>
}

export function ListImage({ thumbnail, site, children }: {
  thumbnail?: string | null, site?: string | null, children: ReactNode,
}) {
  const photo = articleImageUrl(thumbnail)
  const icon = favicon(site)
  return <ImagePreview key={JSON.stringify([photo, icon])} photo={photo} icon={icon}>{children}</ImagePreview>
}

function ImagePreview({ photo, icon, iconClass = 'link-icon', children }: {
  photo?: string, icon?: string, iconClass?: string, children: ReactNode,
}) {
  const [photoFailed, setPhotoFailed] = useState(false)
  const [iconFailed, setIconFailed] = useState(false)
  const showingPhoto = !!photo && !photoFailed
  const src = showingPhoto ? photo : !iconFailed ? icon : undefined
  return <span className={showingPhoto ? 'link-icon list-photo' : iconClass} aria-hidden="true">
    {src ? <img key={src} src={src} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer"
      onError={() => showingPhoto ? setPhotoFailed(true) : setIconFailed(true)} /> : children}
  </span>
}
