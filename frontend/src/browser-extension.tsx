import { Download } from 'lucide-react'

export const browserExtensionPath = '/account/browser-extension'

function currentBrowser({ userAgent, maxTouchPoints }: Navigator) {
  if (/\b(?:Edg|EdgA|EdgiOS|OPR|OPT|SamsungBrowser|Firefox|FxiOS)\//i.test(userAgent)) return 'other'
  if (/\b(?:Chrome|CriOS)\//i.test(userAgent)) return 'chrome'
  if (/\bVersion\/[\d.]+.*\bSafari\//i.test(userAgent)) {
    return /\bMacintosh\b/.test(userAgent) && maxTouchPoints < 2 ? 'safari-mac' : 'safari-mobile'
  }
  return 'other'
}

export function BrowserExtensionPage() {
  const browser = currentBrowser(navigator)
  return <section className="account-page browser-extension-page" aria-labelledby="extension-heading">
    <header>
      <h1 id="extension-heading">Download Browser Extension</h1>
    </header>
    <section className="account-card">
      {browser === 'safari-mac' ? <>
        <h2>Safari for Mac</h2>
        <p>Download the development build for this Reader Station address, then load it as a temporary extension in Safari.</p>
        <a className="primary" href="/safari-extension.zip" download>
          <Download size={18} aria-hidden="true" />Download Safari extension
        </a>
        <h3>Install in Safari</h3>
        <ol>
          <li>Unzip the download to get the <strong>Reader Station</strong> folder.</li>
          <li>In Safari, open <strong>Settings → Advanced</strong> and turn on <strong>Show features for web developers</strong>.</li>
          <li>Open <strong>Settings → Developer → Add Temporary Extension</strong> and select the extracted folder.</li>
          <li>Allow the extension on this Reader Station site in the Safari profile where you use it.</li>
        </ol>
      </> : browser === 'chrome' ? <>
        <h2>Chrome</h2>
        <p>The Chrome extension is coming later. The development download is available in Safari on a Mac.</p>
      </> : <>
        <h2>Safari for Mac</h2>
        <p>Open this Reader Station address in Safari on a Mac to download and install the development extension.</p>
      </>}
    </section>
  </section>
}
