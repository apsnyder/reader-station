# Using Reader Station

[Feeds](#add-a-feed) · [Bookmarks](#bookmarks) · [Read Later](#read-later) · [Organization and settings](#folders-and-tags) · [Reader](#reader) · [Import and export](#import-and-export)

## Add a feed

Enter a publisher name, keywords, a website, or a direct feed URL in **Add Feed**. Keyword matches come from the shared catalog. For a URL, the worker also checks feeds from the catalog, feeds advertised by the site, and common RSS and Atom paths such as `/feed/`, `/rss.xml`, and `/atom.xml`. Known public feeds can be checked independently of a gated homepage. If discovery finds no feed, try a direct feed URL or choose **Add URL anyway** to let Reader Station retry it in the background.

Open **Explore** above Settings in the Feeds sidebar. **For You** shows up to ten feeds based on topics in your subscriptions, with popular catalog picks when you’re just getting started. Search by topic or publisher to find matches across the full catalog. **From My Bookmarks** shows catalog feeds from domains in your recent bookmarks. **More From Publishers You Follow** shows additional catalog feeds from publishers you already subscribe to. Both sections let you check those sites for more feeds on demand. Suggestions use your account’s bookmarks and subscriptions. The catalog is shared across accounts.

The starter catalog has 264 public RSS and Atom feeds, with an emphasis on technology, Apple, business, markets, startups, software, and science. It combines hand-picked publishers and feeds from [Plenary’s CC0 recommended OPML collection](https://github.com/plenaryapp/awesome-rss-feeds). Each starter URL was checked for RSS or Atom entries when it was selected. The order reflects editorial selection and topic relevance.

For operators, see [Updating the shared catalog](integrations.md#update-the-shared-catalog).

## Saving from Feeds

In Feeds, articles without a publisher URL have a **Read Later** button in the Reader toolbar. Click it to save the article and click it again to remove the saved copy. For articles with a publisher URL, open the **Bookmark** menu to choose **Read Later** or **Save to Bookmarks**. The same actions are available in the article’s **•••** menu in the list. Choose a checked option to remove that copy, including its saved progress or offline copy where applicable. The other destination stays unchanged.

## Bookmarks

New bookmarks appear in **Unfiled** unless you choose a folder. The sidebar’s **Unfiled** view also includes every existing bookmark without a folder. In the confirmation popup, choose **Unfiled** to pick or create a folder, **Info** to change the title, notes, folder, or tags, or **Undo** to remove the new bookmark.

**All Bookmarks** shows a flat table, newest first. Search by name, URL, folder, or tag. Open **Filter and sort** to combine tags and sort by name, URL, folder, or date added. The **Unfiled** table has the same filters and sorts except for Folder. In either view, click the arrow beside **Sort by** to reverse the order. On desktop, you can also select column headings to sort or drag a row to a sidebar folder or **Unfiled**. On narrow screens, use **More bookmark actions** for folder, tag, and import/export controls.

Folders in Bookmarks and Read Later open in **Custom** order. Drag a handle to reorder an item, or focus the handle and press the up or down arrow key. Newly filed items appear first. Use **Filter and sort** for tags or to sort by name, URL (Source in Read Later), or date added. Switch back to **Custom** to see your saved order again. Reordering requires a connection.

In Bookmarks, click the circled **i** to edit the title, URL, notes, folder, and tags. The arrow beside the URL opens it in a new tab. Choose **Save changes** to update the bookmark. Existing Read Later copies keep their original URLs. Notes are private and included in Reader Station ZIP backups. Browser HTML exports omit them.

Click the Read Later icon beside the Info button to save a link. Click the highlighted icon to open the saved item in Read Later. Links using a custom port are saved for original-site viewing only.

## Read Later

In Read Later, the list, article, and book views group Progress, Bookmark, Archive, and Info in the same order. Click Bookmark to save the original URL. A filled icon means the link is already bookmarked. Click it again to remove the bookmark and keep the Read Later copy. Items without an original URL have no bookmark button.

In **Read Later → Add to Read Later**, paste a website or public document URL, or upload a PDF or DRM-free EPUB. Saved articles keep a Reader copy or the available feed excerpt. **Original site** opens the publisher in a new tab. A URL remains saved when the publisher’s text is unavailable.

PDFs and EPUBs open in the document reader. Use the navigation panel for contents, thumbnails, and page bookmarks. PDFs show page labels from the file when available and accept a label or page number in **Go to page**. EPUBs show publisher page labels when supplied, section-relative pages for reflowable text, and page or spread numbers for fixed-layout books. Reflowable EPUB thumbnails show section starts. Use **Back in book** and **Forward in book** to retrace jumps, and choose single-page or two-page paginated reading or continuous scrolling. Reading positions and page bookmarks are saved to your account.

Choose **Keep offline** on a saved item before disconnecting. Open the same Reader Station address in the same browser profile to read the stored article text or document. Offline positions sync when you reconnect or reopen the item online. Offline downloads require HTTPS or a loopback address. Signing out removes downloads from that browser. The default direct upload limit is 64 MiB. Operators can lower it. URL imports use the worker’s 8 MiB download limit. DRM-protected EPUBs and password-protected PDFs require a compatible external reader.

Choose **Read Later** to search the saved items table. **Filter and sort** combines tags with **Web Pages** (including saved feed articles) or **Books** (PDFs and EPUBs). Use the arrow beside **Sort by** to reverse the order. Open an item by name. **Source** shows a clickable publisher URL when available, otherwise the source name or file format.

**In Progress** lists items you’ve started. Opening an item adds it automatically. Use the circular button to add or remove an item manually. Reaching the bottom of an article or navigating to the end of a book marks it complete. For short items or external pages, use **Mark complete** in the reader toolbar. Completed and manually removed items stay out of In Progress until you add them back.

In Read Later, choose **Archive** beside Folder in Info or use the archive icon on the row or in the reader. Find archived items below Tags in the sidebar. **Unarchive** returns an item to its saved folder with its tags, reading position, and document bookmarks intact. Archive and Unarchive save your edits and leave Info open. Undo inside the dialog reverses the archive action.

Choose the circled **i** on a Read Later row or in the article or book toolbar, or choose **Info** in the save confirmation to change the title, add private notes, and assign a folder and tags. The editor shows the original URL when available, date added, format, and whether you have an offline copy on this device. Size measures the original file for documents or the saved Reader text for articles. Read Later backups include your notes and title changes.

Use **Undo** to reverse a save, archive, restore, or manual reading status change. Undoing a removal from a feed saves the article again, including its folder, tags, reading status, and article position.

Choose **Recently viewed** below the tags for the last 10 distinct Read Later items you opened, including archived items, newest first. Opening an original site from the list counts too. Archived items stay out of all tag views, including filtered history. Read Later keeps its own history separate from Feeds. Offline, you’ll see recently opened items available for offline reading on this device.

## Folders and tags

Choose **Feeds**, **Bookmarks**, or **Read Later** in the header. The sidebar lists folders and tags for the active mode. Choose **All Feeds** to see articles from all subscriptions. Feed folders include articles from their subfolders.

In Feeds, choose **Recently viewed** below the tags to see the last 10 distinct articles you opened in Reader or directly from the list on the publisher’s site. Reopening an article moves it to the top in the default sort order. Your account keeps this list across devices, even for articles you leave unread.

In All Feeds or a folder or tag view, choose **View Subscriptions** to manage subscriptions and **View Articles** to return to the timeline. To edit a feed folder, choose **View Subscriptions** and click the pencil in the toolbar. The All Feeds subscription view has a searchable, expanded folder tree. Use each section’s overview toolbar to create folders or import and export that section. On narrow screens, open **More subscription actions** (•••) beside **View Articles** to reach these controls and **Manage tags**. Choose **Manage tags** to create, rename, or delete tags. Choose **Subscribed** in Add Feed or Explore to unsubscribe with confirmation.

In an item dialog, click a tag chip to select it. Type a new tag and press Enter or select the plus button to create and select it. Click a sidebar tag to apply it and click it again to clear it. In Feeds, sidebar tag changes open the article timeline for the resulting filters. Choose **New Tag** in **Manage tags** to create a tag from the overview. New and renamed tags cannot contain spaces.

Open **Feed info → Edit Feed** on a subscription timeline to manage its settings, or use the subscription’s pencil in the tree or discovery. **Default opening mode** is part of **Edit Feed**. Use the pencil for folders and subscriptions or the Info button for bookmarks and Read Later items to change their organization, rename them, or delete them. Choose one folder or leave the item at the top level. Drag the handle to a destination folder or the **Move to top level** drop target. Use the folder selector in the edit dialog to browse the hierarchy and move items by keyboard or touch. Choose **New folder…** at the bottom of the selector to create a folder with an optional parent and select it for the item. Items can have any number of tags and must match every selected tag. Moving a folder keeps its contents and descendants. To delete a folder, move its contents first. Deleting a tag removes that tag from its items.

Open **Filter and sort** above any feed article list. Choose **Today** to show only articles published today in your display time zone. Undated articles are excluded while Today is active. Combine it with **Unread Only**, sorting, and tags in any folder or individual feed. Click any active filter below the article toolbar to remove just that filter. The list shows articles from subscriptions with every selected tag. Click a tag again to remove it. Under **Settings**, choose **Device**, **UTC**, or a regional time zone with its current GMT offset, and select a 12- or 24-hour clock for feed timestamps. Use the circular arrow next to **All Feeds** to request an immediate check of your RSS and Atom subscriptions. Feeds that are already queued or were just checked keep their existing schedule. Open **Settings** at the bottom of the sidebar to set the appearance, layout density, start page, and number of article preview lines. Under **Layout Density**, choose **Compact**, **Comfortable** (default), or **Spacious** to adjust list rows and sidebar spacing. Choose whether feed articles are marked read manually, after opening, or after scrolling in Reader. Turn on **Show images in article lists** to see each article’s thumbnail. If it’s missing or fails to load, the list shows the subscription’s HTTPS favicon or a generic RSS icon. The subscription tree, All Bookmarks, and Read Later show available HTTPS site favicons independently. Bookmarks and Read Later show only directly assigned items inside a folder. Reader Station saves these choices in the browser.

Open **Settings → User** to see your sign-in details and totals for subscriptions, bookmarks, and Read Later. Download section ZIPs under **Save Backups**. Each bulk deletion also asks you to confirm and offers a ZIP backup first. The archives include account data in JSON and original documents for Read Later. Feed and bookmark archives also include the OPML and bookmark HTML files for reimport. Bulk deletion keeps folders and tags available for reuse. Deleting feeds preserves public articles followed by other accounts and copies already saved to Read Later. Use **Restore from Backup** on the User tab with the matching Reader Station ZIP to add missing items, organization, reading state, and original documents. The restore keeps existing items and reports skipped duplicates. ZIP uploads default to 256 MiB compressed and 512 MiB expanded. See the [guardrails and recovery runbook](../deploy/runbooks/reader-guardrails.md) for operator controls and backup drills.

## Reader

Set the default article text size and theme for Feed and Read Later in **Settings**. Use **Settings → Reader layout** to choose a pop-up or a right column. On narrow screens Reader opens as a pop-up. Open **Aa** in the Reader toolbar to change type size or use the theme icons to select App appearance, Light, Dark, or Sepia. The toolbar also lets you mark the article read, save a bookmark, and share its link. Reader appearance and reading position sync across devices signed into the same account. Reader restores the saved paragraph and text offset when available and falls back to an approximate position after article edits.

Open **Edit Feed → Default opening mode** to choose **RSS content**, **Open web content**, **Use my browser session**, or **Direct link to web**. The article’s three-dot menu overrides the default. The Article content selector inside Reader switches between RSS content, open web content, and browser-session content. RSS content shows the feed’s body and inline images. Open web content preserves headings, nested lists, block quotes, code, emphasis, and links from the publisher’s public page. Newly captured Read Later pages use the same formatting offline. Use my browser session loads the article on demand through the signed-in Safari profile. Direct link to web opens the publisher in a new tab.

### Use your Safari session

1. In Safari on a Mac, open **Account → Download Browser Extension**, download the Safari build, and follow the installation steps on that page. Reader Station packages the temporary extension for the address you use. The Chrome build is pending.
2. Allow the extension on Reader Station in the Safari profile where you use it. On each publisher site, sign in normally, then open the Reader Station toolbar button and select **Allow this publisher**. Approve the site access in Safari. If the publisher stays set to Ask, use **Safari Settings → Websites → Reader Station** to allow that publisher.
3. In Reader Station, set the feed to **Use my browser session**. Future articles open in Reader using the existing publisher session. If Safari needs a new sign-in, open the publisher from Reader, sign in, then return and select **Try again**.

On a webpage, open the Reader Station Safari toolbar menu and choose **Add RSS feeds** to check the current site for feeds, or **Add bookmark** to review and save its URL and title. Both actions open Reader Station in a new tab.

After an upgrade or address change, download and reload the extension. It reads the visible article only when you open it, using a tab in the same Safari window. Publisher credentials and extracted text stay in the browser. Reader shows the available RSS content if Safari access is missing, the publisher session has expired, or extraction fails.


## Import and export

Use **Import bookmarks** in the All Bookmarks toolbar to import Chrome or Safari bookmark HTML or a Safari browsing-data ZIP. Choose **Export bookmarks** to download bookmark HTML. The browser extracts only `Bookmarks.html` from a ZIP and sends bookmark and folder records to Reader Station. If Safari localized the filename, extract the bookmark HTML and select it directly. An Apple Reading List folder in the bookmark HTML imports as an ordinary bookmark folder.

Choose **All Feeds → View Subscriptions** to find **Import OPML** and **Export OPML** in the toolbar. The preview shows new items and folders, duplicates, and invalid or unsupported entries. Reader Station combines same-named folders at the same location. Imports skip feed or bookmark URLs already present in the account or earlier in the same file. Reimporting preserves saved titles, folder assignments, and settings. Exports include saved records, nested folders, and empty folders. OPML uses the discovered feed URL when available. Bookmark HTML and OPML leave app tags and Reader settings in Reader Station.

Imports accept HTML or OPML documents up to 8 MiB, up to 2,000 folders and 10,000 entries per file, and up to 64 nested folder levels. The Safari ZIP limit is 128 MiB and 1,024 entries, with an 8 MiB limit on the selected bookmark entry after expansion. Feed imports respect the account’s subscription quota (100 by default). Unsupported entries are reported so valid entries can still be imported.

## Feed polling

The worker queues a check when you add a feed, then polls it approximately every ten minutes. Set `READER_FEED_POLL_MINUTES` in Compose, `FEED_POLL_MINUTES` for a plain container, or `worker.feedPollMinutes` in Helm to choose an interval from five to fifteen minutes. Select a subscription in Feeds to check its status. The account refresh button queues up to 20 sources at once, skipping sources checked in the last minute. The default budget is 30 sources per account per 15-minute window. Failed checks retry with backoff, and the Feeds view preserves your position when new items arrive.

The fetcher accepts public HTTP and HTTPS on the default ports. It checks every connection and redirect destination, limits each download to 8 MiB and normalizes up to 500 entries per feed check, and rejects XML DTDs. Unsubscribing removes the source from your view and leaves its existing bookmarks available.
