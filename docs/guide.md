# Using Reader Station

[Install](#install-reader-station) · [Feeds](#add-a-feed) · [Bookmarks](#bookmarks) · [Read Later](#read-later) · [Organization and settings](#folders-and-tags) · [Reader](#reader) · [Import and export](#import-and-export)

## Install Reader Station

Open the production app over HTTPS or on a loopback address and choose **Account → Install Reader Station**. Use the browser prompt if available. On iPhone or iPad, open the site in Safari, tap **Share → Add to Home Screen**, turn on **Open as Web App** if shown, and tap **Add**. On a Mac, Safari offers **File → Add to Dock**.

Launch the installed app online once and sign in if requested. The app opens your selected start page. Where supported, the app icon offers shortcuts to Feeds, Bookmarks, and Read Later. Use the back arrow to return to the previous page in the app.

Open items in **Read Later** and choose **Keep offline** from the installed app. Wait for **Remove offline copy** to appear before disconnecting. The first PDF or EPUB download also saves its reader. Downloads belong to this browser or installed app and can be removed by clearing site data or signing out.

When offline, the app launches into **Read Later**. Other sections offer a link to your downloads and a **Retry** button. Feeds, Bookmarks, account settings, and links to publisher sites need a connection.

When an update is ready, choose **Update now** to reload the current view, or close the notice to keep reading. Finish any edits first. The app keeps downloaded items and saved positions. If the update fails to download, the current version stays available.

## Search

Choose the magnifying glass in the toolbar to search articles, subscriptions, bookmarks, saved items, or the Explore catalog. The field opens beside the toolbar title when there’s room. It can replace the title in tighter spaces or open below it in narrow columns. Select **Close search** (×) or press Escape to clear the search and hide the field.

In Bookmarks and Read Later, search stays within the current list, including **Unfiled**, **In Progress**, **Archive**, and **Recently viewed**. In a folder, it checks only items directly in that folder. Search matches titles, URLs, and tags. Read Later also matches sources and file formats. Search keeps your filters and sort order. Switching lists or folders clears the search.

In a Feeds article list, search matches text in headlines, feed content, author names, and subscription names, including articles you have not scrolled to yet. Your filters still apply. Unread counts in the toolbar, new article notifications, and **Mark All as Read** apply to the matching articles.

## Add a feed

Enter a publisher name, keywords, a website, or a direct feed URL in **Add Feed**. Keyword matches come from the shared catalog. For a URL, the worker also checks feeds from the catalog, feeds advertised by the site, and common RSS and Atom paths such as `/feed/`, `/rss.xml`, and `/atom.xml`. Known public feeds can be checked independently of a gated homepage. If discovery finds no feed, try a direct feed URL or choose **Add URL anyway** to let Reader Station retry it in the background.

Open **Explore** above Settings in the Feeds sidebar. **For You** shows up to ten feeds based on topics in your subscriptions, with popular catalog picks when you’re just getting started. Search by topic or publisher to find matches across the full catalog. **From My Bookmarks** shows catalog feeds from domains in your recent bookmarks. **More From Publishers You Follow** shows additional catalog feeds from publishers you already subscribe to. Both sections let you check those sites for more feeds on demand. Suggestions use your account’s bookmarks and subscriptions. The catalog is shared across accounts.

The starter catalog has 264 public RSS and Atom feeds, with an emphasis on technology, Apple, business, markets, startups, software, and science. It combines hand-picked publishers and feeds from [Plenary’s CC0 recommended OPML collection](https://github.com/plenaryapp/awesome-rss-feeds). Each starter URL was checked for RSS or Atom entries when it was selected. The order reflects editorial selection and topic relevance.

For operators, see [Updating the shared catalog](integrations.md#update-the-shared-catalog).

## Saving from Feeds

In Feeds, articles without a publisher URL have a **Read Later** button in the Reader toolbar. Click it to save the article and click it again to remove the saved copy. For articles with a publisher URL, open the **Bookmark** menu to choose **Read Later** or **Save to Bookmarks**. In the article list, use the **Read Later** icon at the bottom right of the row or open **•••** for **Save to Bookmarks** and article opening options. Choose a checked option to remove that copy, including its saved progress or offline copy where applicable. The other destination stays unchanged.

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

In Read Later, choose **Archive** beside Folder in Info or use the archive icon on the row or in the reader. Find archived items above Recently viewed in the sidebar. **Unarchive** returns an item to its saved folder with its tags, reading position, and document bookmarks intact. Archive and Unarchive save your edits and leave Info open. Undo inside the dialog reverses the archive action.

Choose the circled **i** on a Read Later row or in the article or book toolbar, or choose **Info** in the save confirmation to change the title, add private notes, and assign a folder and tags. The editor shows the original URL when available, date added, format, and whether you have an offline copy on this device. Size measures the original file for documents or the saved Reader text for articles. Read Later backups include your notes and title changes.

Use **Undo** to reverse a save, archive, restore, or manual reading status change. Undoing a removal from a feed saves the article again, including its folder, tags, reading status, and article position.

Choose **Recently viewed** in the sidebar for the last 10 distinct Read Later items you opened, including archived items, newest first. Opening an original site from the list counts too. Archived items stay out of all tag views, including filtered history. Read Later keeps its own history separate from Feeds. Offline, you’ll see recently opened items available for offline reading on this device.

## Folders and tags

Choose **Feeds**, **Bookmarks**, or **Read Later** in the header. The sidebar lists folders for the active mode. Reader Station remembers which folders you leave open in each section, separately for desktop and mobile. Closing a parent folder preserves your choices inside it. The button beside the sidebar heading shows **Collapse All** when any folder is expanded and **Expand All** when all folders are closed. It applies to every level, including hidden subfolders. In Bookmarks and Read Later, the toolbar, active filters, and table headings stay visible as you scroll. Narrow screens show stacked rows with the toolbar and filters above them. In Feeds, select the arrow beside a folder to see its subfolders and subscriptions. Select a subscription to read its articles. The circled i beside the subscription name in the toolbar opens **Feed info**. Subscriptions without a folder appear at the top level.

The numbers beside feed folders and subscriptions show their unread totals across all dates and tags. A folder includes its subfolders and counts each feed once. To hide these numbers for your current browser profile, turn off **Show unread counts in the Feeds sidebar** in **Settings → Display**.

Choose **All Feeds** to see articles from all subscriptions. Select a folder name to see articles from that folder and its subfolders. Bookmarks and Read Later show only directly assigned items inside a folder. In narrow lists, the title and URL appear above the action buttons. The date appears below the folder name.

In Feeds, choose **Recently viewed** in the sidebar to see the last 10 distinct articles you opened in Reader or directly from the list on the publisher’s site. Reopening an article moves it to the top in the default sort order. Your account keeps this list across devices, even for articles you leave unread.

Choose **All Feeds → View Subscriptions** to search the full subscription tree. The tree fills the main column. The toolbar and any open search field stay visible as you scroll. To edit a feed folder, click the pencil beside its name in this tree. Choose **View Articles** to return to the timeline. If you filter All Feeds by tag, you can switch between matching articles and subscriptions without clearing the filters. Use each section’s overview toolbar to create folders or import and export that section. On narrow screens, open **More subscription actions** (•••) beside **View Articles** to reach these controls and **Manage tags**. Choose **Manage tags** to create, rename, or delete tags. Choose **Subscribed** in Add Feed or Explore to unsubscribe with confirmation.

In an item dialog, click a tag chip to select it. Type a new tag and press Enter or select the plus button to create and select it. In Feeds, Bookmarks, and Read Later, open **Filter and sort** to select tags. Results must match every selected tag. Click a selected tag again to clear it. Choose **New Tag** in **Manage tags** to create a tag from the overview. New and renamed tags cannot contain spaces.

Open **Feed info** from the subscription tree, timeline, or discovery results. Select the name at the top to rename your subscription. The RSS or Atom URL below it opens in a new tab and is read-only. Use the circular arrow beside it to refresh the feed. **Date added** shows when you subscribed. **Last updated** shows the last successful feed check or virtual feed update. **Last article** shows how long ago the newest article appeared in the timeline.

Use the pencil for folders or the Info button for subscriptions, bookmarks, and Read Later items to change their organization, rename them, or remove them. Choose one folder or leave the item at the top level. Drag the handle to a destination folder or the **Move to top level** drop target. Use the folder selector in the edit dialog to browse the hierarchy and move items by keyboard or touch. Choose **New folder…** at the bottom of the selector to create a folder with an optional parent and select it for the item. Items can have any number of tags. Moving a folder keeps its contents and descendants. To delete a folder, move its contents first. Deleting a tag removes that tag from its items.

Select the subscription icon or name in the article list or Reader to open its feed. The unread dot appears before the icon or, if there is no icon, before the name. The date below the summary shows **Today**, **Yesterday**, or a calendar date in your display time zone. The compact time uses a 24-hour clock unless you choose a 12-hour clock in Settings. Hover over the time for the full timestamp. Below the summary, click the circle to mark an article as read or the check to mark it as unread. You can undo the change from the notification.

The Settings tabs and Explore search field stay visible as you scroll. On narrow screens, tap the menu at the left of the toolbar in the Feeds timeline, View Subscriptions, Bookmarks, Read Later, Settings, or Explore. The sidebar opens over the list. Choose a destination, tap outside the sidebar, or press Escape to dismiss it.

The **n unread** button above the article list counts unread articles in the current view, including pages you haven’t loaded. Click it to see only unread articles. Click it again to include read articles. The button stays available when sidebar counts are hidden.

The toolbar and active filters stay visible as you scroll. Open the double check menu beside the unread count to mark all matching articles as read or limit the change to articles older than today, a week, or 30 days. Today starts at midnight in your display time zone. The other options count back 7 or 30 days from the current time. If the feed omits a publication date, Reader Station uses the time it received the article.

Selecting an option applies it immediately to the filtered list, including matching articles you haven’t scrolled to yet. New arrivals stay unread. The popup shows how many articles changed. Choose **Undo** to reverse that action.

Scroll toward the bottom of the list to load more articles automatically. This works in either sort direction. If loading fails, select **Retry** at the end of the list.

Open **Filter and sort** and choose **Today** to show only articles published today in your display time zone. Undated articles are excluded while Today is active. Combine Today with the unread button, sorting, and tags in any folder or individual feed. Click Today or any tag below the article toolbar to remove just that filter. Use the circular arrow next to **All Feeds** to request an immediate check of your RSS and Atom subscriptions. Feeds that are already queued or were just checked keep their existing schedule.

## Display settings

Open **Settings → Display** to see which browser profile is active. Reader Station syncs your choices across desktop browsers and keeps a separate set for mobile browsers. Resizing the window leaves the active profile unchanged. After an upgrade, the first browser with saved choices can fill an empty profile. Other browsers then use the account settings.

Choose the appearance, start page, and number of article preview lines. Choose **Device**, **UTC**, or a regional time zone and a 12- or 24-hour clock. In Feeds, Bookmarks, and Read Later, list dates show **Today**, **Yesterday**, or the month and day, followed by the time. Dates from earlier years include the year, as in **Dec 21, 2025 at 09:52**. In Bookmarks and Read Later, the date shows when you added the item. Hover over a date for the full timestamp. Under **Layout Density**, choose **Compact**, **Comfortable** (default), or **Spacious** to adjust list rows and sidebar spacing. In Feeds, this also changes the spacing between articles and the maximum thumbnail size. Choose whether feed articles are marked read manually, after opening, or after scrolling in Reader. Turn on **Show images in article lists** to see each article’s thumbnail. If the thumbnail is missing or fails to load, the text fills the row. Read articles use softer text than unread articles. The Feeds sidebar, subscription tree, All Bookmarks, and Read Later show available HTTPS icons even when article images are off. If no favicon loads, the subscription name appears without an icon.

When the sidebar sits beside the content, drag its right edge to resize it, or focus the divider and use the left and right arrow keys. Feeds, Bookmarks, and Read Later each remember their own width for your active display profile. Double-click the divider or press Enter to restore the default. A narrower window temporarily limits the sidebar width without changing the saved size.

## Account and backups

Open **Settings → User** to see your sign-in details and totals for subscriptions, bookmarks, and Read Later. Download section ZIPs under **Save Backups**. Each bulk deletion also asks you to confirm and offers a ZIP backup first. The archives include account data in JSON and original documents for Read Later. Feed and bookmark archives also include the OPML and bookmark HTML files for reimport. Bulk deletion keeps folders and tags available for reuse. Deleting feeds preserves public articles followed by other accounts and copies already saved to Read Later. Use **Restore from Backup** on the User tab with the matching Reader Station ZIP to add missing items, organization, reading state, and original documents. The restore keeps existing items and reports skipped duplicates. ZIP uploads default to 256 MiB compressed and 512 MiB expanded. See the [guardrails and recovery runbook](../deploy/runbooks/reader-guardrails.md) for operator controls and backup drills.

## Reader

In **Settings → Display → Reader layout**, **Auto** is the desktop default. It opens an article in a third column when the window is wide enough and in a pop-up on smaller screens. **Pop-up** is the mobile default and opens a dialog at any width. Existing choices are preserved.

In the three-column view, drag the divider between the article list and Reader, or focus it and use the left and right arrow keys. Double-click the divider or press Enter to reset it. The width syncs with your active display profile. Closing Reader centers the article list and toolbar in the space beside the sidebar. Square thumbnails shrink with the width of the article list. When the available space exceeds the list’s 765 px limit, extra spacing replaces the lines between articles.

Set the default article text size and theme for Feed and Read Later in **Settings**. Open **Aa** in the Reader toolbar to change type size or use the theme icons to select App appearance, Light, Dark, or Sepia. The toolbar also lets you mark the article read, save a bookmark, and share its link. Article appearance follows the mobile or desktop profile. Reading position syncs across both profiles. Reader restores the saved paragraph and text offset when available and falls back to an approximate position after article edits.

Open **Feed info → Default opening mode** to choose **RSS content**, **Open web content**, **Use my browser session**, or **Direct link to web**. The article’s three-dot menu overrides the default. The Article content selector inside Reader switches between RSS content, open web content, and browser-session content. RSS content shows the feed’s body and inline images. Open web content preserves headings, nested lists, block quotes, code, emphasis, and links from the publisher’s public page. Newly captured Read Later pages use the same formatting offline. Use my browser session loads the article on demand through the signed-in Safari profile. Direct link to web opens the publisher in a new tab.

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
