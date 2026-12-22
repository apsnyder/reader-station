import { fromMarkdown } from 'mdast-util-from-markdown'
import { gfmTableFromMarkdown } from 'mdast-util-gfm-table'
import { mathFromMarkdown } from 'mdast-util-math'
import { gfmTable } from 'micromark-extension-gfm-table'
import { math } from 'micromark-extension-math'
import type { Nodes } from 'mdast'
import type { ReaderContent } from './reader-markup'

const headings = ['h1', 'h2', 'h3', 'h4', 'h5', 'h6'] as const
type Element = Exclude<ReaderContent, string>

export function parseReaderMarkdown(body: string) {
  const source = body.replace(/\r\n?/g, '\n').replace(/^(?:[\t ]*\n)+/, '')
  const root = fromMarkdown(source, {
    extensions: [gfmTable(), math({ singleDollarTextMath: false })],
    mdastExtensions: [gfmTableFromMarkdown(), mathFromMarkdown()],
  })
  const definitions = new Map<string, string>()
  function collectDefinitions(node: Nodes, depth = 0) {
    if (depth >= 32) return
    if (node.type === 'definition' && !definitions.has(node.identifier)) definitions.set(node.identifier, node.url)
    if ('children' in node) node.children.forEach(child => collectDefinitions(child, depth + 1))
  }
  collectDefinitions(root)

  function convert(node: Nodes, depth = 0): ReaderContent[] {
    if (depth >= 32) return []
    const element = (tag: Element['tag'], options: Pick<Element, 'href' | 'start'> = {}): Element[] => [{
      tag, ...options, children: 'children' in node ? node.children.flatMap(child => convert(child, depth + 1)) : [],
    }]
    switch (node.type) {
      case 'text': return [node.value]
      case 'paragraph': return element('p')
      case 'heading': return element(headings[node.depth - 1])
      case 'blockquote': return element('blockquote')
      case 'list': return node.ordered ? element('ol', { start: node.start ?? 1 }) : element('ul')
      case 'listItem': return element('li')
      case 'table': {
        const [header, ...rows] = node.children
        if (!header) return []
        const renderRow = (row: typeof header, tag: 'th' | 'td'): Element => ({
          tag: 'tr',
          // GFM pads short rows and ignores cells beyond the header width.
          children: header.children.map((_, column) => ({
            tag,
            align: node.align?.[column] ?? undefined,
            children: row.children[column]?.children.flatMap(child => convert(child, depth + 1)) ?? [],
          })),
        })
        return [{ tag: 'table', children: [
          { tag: 'thead', children: [renderRow(header, 'th')] },
          ...(rows.length ? [{ tag: 'tbody' as const, children: rows.map(row => renderRow(row, 'td')) }] : []),
        ] }]
      }
      case 'strong': return element('strong')
      case 'emphasis': return element('em')
      case 'link': return element('a', { href: node.url })
      case 'linkReference': return element('a', { href: definitions.get(node.identifier) })
      case 'inlineCode': return [{ tag: 'code', children: [node.value] }]
      case 'code': return [{ tag: 'pre', children: [{ tag: 'code', children: [node.value] }] }]
      case 'inlineMath': return [{ tag: 'math-inline', children: [node.value] }]
      case 'math': return [{ tag: 'math-display', children: [node.value] }]
      case 'break': return [{ tag: 'br' }]
      case 'thematicBreak': return [{ tag: 'hr' }]
      case 'image':
      case 'imageReference': return node.alt ? [node.alt] : []
      default: return []
    }
  }

  const offsets: number[] = []
  const content = root.children.flatMap(node => {
    const rendered = convert(node)
    if (rendered.length) offsets.push(node.position?.start.offset ?? 0)
    return rendered
  })
  const breaks = Array.from(source.matchAll(/\n[\t ]*\n+/g), match => match.index)
  function imagePosition(afterParagraph: number) {
    if (afterParagraph === 0) return 0
    // Keep blank-line placement compatible with plain bodies. A list or quote stays intact.
    const boundary = breaks[afterParagraph - 1] ?? source.length
    const next = offsets.findIndex(offset => offset >= boundary)
    return next === -1 ? offsets.length : next
  }
  return { content, imagePosition }
}
