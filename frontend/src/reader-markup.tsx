import { createElement, Fragment, useMemo } from 'react'
import type { ReactNode } from 'react'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import type { components } from './api-schema'
import { createArticleAnchor } from './reading-progress'

type ReaderNode = components['schemas']['ReaderNode']
export type ReaderContent = string | {
  tag: ReaderNode['tag'] | 'hr' | 'table' | 'thead' | 'tbody' | 'tr' | 'th' | 'td' | 'math-inline' | 'math-display',
  children?: ReaderContent[], href?: string | null, start?: number, align?: 'left' | 'center' | 'right',
}
type Content = ReaderContent
const inline = new Set(['strong', 'em', 'del', 'code', 'u', 'sub', 'sup', 'a', 'br', 'math-inline'])
const headings = ['h1', 'h2', 'h3', 'h4', 'h5', 'h6'] as const

function text(child: Content): string {
  return typeof child === 'string' ? child : child.children?.map(text).join('') ?? ''
}

function headingLevel(child: Content) {
  return typeof child !== 'string' && /^h[1-6]$/.test(child.tag) ? Number(child.tag[1]) : 0
}

function ReaderEquation({ latex, display, anchor }: { latex: string, display: boolean, anchor?: string }) {
  const html = useMemo(() => {
    if (!latex.trim() || latex.length > 4096) return undefined
    try {
      return katex.renderToString(latex, {
        displayMode: display, output: 'htmlAndMathml', trust: false, strict: 'error',
        maxSize: 20, maxExpand: 256,
      })
    } catch {
      return undefined
    }
  }, [latex, display])
  const Tag = display ? 'div' : 'span'
  const className = display ? 'reader-equation-display' : 'reader-equation-inline'
  // Only KaTeX's output is inserted as markup. Unsupported source is escaped by React.
  return html
    ? <Tag className={className} data-reader-anchor={anchor} dangerouslySetInnerHTML={{ __html: html }} />
    : <Tag className={className} data-reader-anchor={anchor}><code className="reader-equation-fallback">{latex}</code></Tag>
}

function webLink(href: string | null | undefined) {
  if (!href) return undefined
  try {
    const url = new URL(href)
    return (url.protocol === 'https:' || url.protocol === 'http:') && !url.username && !url.password ? url.href : undefined
  } catch {
    return undefined
  }
}

export function ReaderMarkup({ content, title, headingBase, afterBlock }: {
  content: Content[], title?: string, headingBase: 2 | 3, afterBlock?: (position: number) => ReactNode,
}) {
  const visible = content.filter(child => typeof child !== 'string' || child.trim())
  const normalizeTitle = (value: string) => value.trim().toLowerCase().replace(/\s+/g, ' ')
  if (title && visible[0] && headingLevel(visible[0])) {
    const articleTitle = normalizeTitle(title)
    const heading = normalizeTitle(text(visible[0]))
    if (heading === articleTitle || articleTitle.startsWith(heading + ' | ')) visible.shift()
  }
  const firstLevel = Math.min(6, ...visible.map(headingLevel).filter(Boolean))
  const anchorFor = createArticleAnchor()
  const anchor = (value: string) => ({ 'data-reader-anchor': value.trim() ? anchorFor(value.trim()) : undefined })

  function renderChildren(children: Content[], anchorRuns: boolean): ReactNode[] {
    if (!anchorRuns) return children.map(render)
    const result: ReactNode[] = []
    let run: Content[] = []
    function flush() {
      if (!run.length) return
      result.push(<span key={result.length} {...anchor(run.map(text).join(''))}>{run.map(render)}</span>)
      run = []
    }
    for (const child of children) {
      if (typeof child === 'string' || inline.has(child.tag)) run.push(child)
      else {
        flush()
        result.push(render(child, result.length))
      }
    }
    flush()
    return result
  }

  function render(child: Content, key: number): ReactNode {
    if (typeof child === 'string') return child
    const { tag, children = [], href, start, align } = child
    if (tag === 'br') return <br key={key} />
    if (tag === 'hr') return <hr key={key} />
    if (tag === 'math-inline' || tag === 'math-display') {
      const latex = text(child)
      const display = tag === 'math-display'
      return <ReaderEquation key={key} latex={latex} display={display} anchor={display ? anchor(latex)['data-reader-anchor'] : undefined} />
    }
    if (tag === 'table') return <div key={key} className="reader-table-scroll" role="region" aria-label="Article table" tabIndex={0}>
      <table>{renderChildren(children, false)}</table>
    </div>
    if (tag === 'th' || tag === 'td') return createElement(tag, {
      key, scope: tag === 'th' ? 'col' : undefined, style: align ? { textAlign: align } : undefined, ...anchor(text(child)),
    }, renderChildren(children, false))
    if (tag === 'a') {
      const target = webLink(href)
      const label = renderChildren(children, false)
      return target
        ? <a key={key} href={target} target="_blank" rel="noopener noreferrer">{label}</a>
        : <Fragment key={key}>{label}</Fragment>
    }
    const level = headingLevel(child)
    const element = level ? headings[Math.min(6, Math.max(headingBase, headingBase + level - firstLevel)) - 1] : tag
    const nested = children.some(node => typeof node !== 'string' && !inline.has(node.tag))
    const track = !inline.has(tag) && tag !== 'ul' && tag !== 'ol'
    return createElement(element, { key, start, ...(track && !nested ? anchor(text(child)) : {}) },
      renderChildren(children, track && nested))
  }

  return <div className="reader-markup">{afterBlock?.(0)}{visible.map((child, index) => <Fragment key={index}>
    {render(child, index)}{afterBlock?.(index + 1)}
  </Fragment>)}</div>
}
