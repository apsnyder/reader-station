(() => {
  if (globalThis.readerStationCapture) return
  const MAX_BLOCKS = 500
  const MAX_LENGTH = 100_000
  const readerTags = new Set('p h1 h2 h3 h4 h5 h6 ul ol li blockquote pre code strong em u del sub sup a br'.split(' '))
  const containers = new Set('article main section div span b i strike s'.split(' '))

  function readerContent(root) {
    let remaining = MAX_LENGTH
    let budget = 5000

    function read(node, depth) {
      if (depth >= 24 || remaining <= 0 || budget <= 0) return []
      budget--
      if (node.nodeType === Node.TEXT_NODE) {
        const value = node.textContent.replace(/\u0000/g, '').slice(0, remaining)
        remaining -= value.length
        return value ? [value] : []
      }
      const tag = node.localName
      if (!readerTags.has(tag) && !containers.has(tag)) return []
      const children = []
      for (const child of node.childNodes) {
        if (remaining <= 0 || budget <= 0) break
        children.push(...read(child, depth + 1))
      }
      if (tag === 'a') {
        const href = node.getAttribute('href')
        if (!href) return children
        try {
          const url = new URL(href, location.href)
          if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && url.href.length <= 2048) {
            return [{tag, children, href: url.href}]
          }
        } catch {
          // Keep the link text when its target cannot be used.
        }
        return children
      }
      const normalized = tag === 'b' ? 'strong' : tag === 'i' ? 'em' : tag === 's' || tag === 'strike' ? 'del' : tag
      return readerTags.has(normalized) ? [{tag: normalized, children}] : children
    }

    const result = []
    for (const node of root.childNodes) {
      if (remaining <= 0 || budget <= 0) break
      result.push(...read(node, 0))
    }
    return result
  }

  function visible(element) {
    const style = getComputedStyle(element)
    return !element.closest('[hidden], [aria-hidden="true"], [inert]') && element.getClientRects().length > 0 &&
      style.visibility === 'visible' && style.display !== 'none' && style.opacity !== '0'
  }

  function capture() {
    const origin = location.origin
    if (/(?:^|\/)(?:log-?in|sign-?in|sign-?up|subscribe|checkout)(?:\/|$)/i.test(location.pathname) ||
        [...document.querySelectorAll('input[type="password"]')].some(visible)) return {origin, status: 'signin'}

    const nodes = document.body?.querySelectorAll('*')
    if (!nodes || nodes.length > 15_000) return {origin, status: 'unavailable'}
    const clone = document.cloneNode(true)
    const copies = clone.body.querySelectorAll('*')
    for (let i = 0; i < nodes.length; i++) {
      const source = nodes[i]
      const style = getComputedStyle(source)
      if (source.hasAttribute('hidden') || source.getAttribute('aria-hidden') === 'true' ||
          source.hasAttribute('inert') || style.display === 'none' || style.visibility === 'hidden' ||
          style.opacity === '0' || source.matches('dialog, [role="dialog"], [aria-modal="true"], script, style, template, iframe, form')) {
        copies[i].remove()
      }
      // A teaser can leave article paragraphs in the DOM below a clipped container.
      if (source.matches('p, h2, h3, h4, li, blockquote, pre')) {
        const box = source.getBoundingClientRect()
        for (let ancestor = source.parentElement; ancestor && ancestor !== document.body; ancestor = ancestor.parentElement) {
          const clipping = getComputedStyle(ancestor).overflowY
          if (clipping !== 'hidden' && clipping !== 'clip') continue
          const frame = ancestor.getBoundingClientRect()
          if (box.bottom <= frame.top || box.bottom > frame.bottom + 2) {
            copies[i].remove()
            break
          }
        }
      }
    }

    const article = new Readability(clone, {charThreshold: 200}).parse()
    if (!article?.content) return {origin, status: 'unavailable'}
    // Keep the extracted HTML inert and send only bounded text and allowed element types.
    const inert = document.createElement('template')
    inert.innerHTML = article.content
    const blocks = []
    let remaining = MAX_LENGTH
    for (const node of inert.content.querySelectorAll('h1,h2,h3,h4,h5,h6,p,li,blockquote,pre')) {
      if (blocks.length >= MAX_BLOCKS || remaining <= 0) break
      if (node.parentElement?.closest('li,blockquote,pre')) continue
      const text = node.textContent.replace(/\u0000/g, '').trim().slice(0, remaining)
      if (!text) continue
      const tag = node.tagName.toLowerCase()
      const kind = tag.startsWith('h') ? 'heading' : tag === 'li' ? 'list' :
        tag === 'blockquote' ? 'quote' : tag === 'pre' ? 'code' : 'paragraph'
      blocks.push({kind, text})
      remaining -= text.length
    }

    const length = MAX_LENGTH - remaining
    const gated = [...document.querySelectorAll('dialog[open], [role="dialog"], main a[href*="subscribe"], article a[href*="login"]')]
      .some(element => visible(element) &&
        /(?:log\s?in|sign\s?in|subscribe|subscriber).{0,55}(?:read|continue|unlock)|(?:read|continue|unlock).{0,55}(?:log\s?in|sign\s?in|subscribe|subscriber)/is
          .test(element.textContent.slice(0, 1_000)))
    if (gated) return {origin, status: 'signin'}
    if (length < 200) return {origin, status: 'unavailable'}
    return {origin, status: 'ready', blocks, content: readerContent(inert.content)}
  }

  globalThis.readerStationCapture = () => {
    try {
      return capture()
    } catch {
      return {origin: location.origin, status: 'unavailable'}
    }
  }
})()
