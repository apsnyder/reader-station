# Reader Station integrations

## MCP and API access

Open **Settings → Application Keys** to create and revoke tokens. Copy a new token when it is created. Connect a Streamable HTTP client to `/mcp` using the same origin as the web app and the header `Authorization: Bearer <token>`.

- **Read** lists and reads permitted bookmarks, subscriptions, articles, folders, and tags.
- **Manage** adds and edits bookmarks and subscriptions, creates and edits folders and tags, assigns organization, and creates and renames virtual feeds.
- **Publish** publishes and revises articles in permitted virtual feeds. Restrict Read or Publish to a single virtual feed from the credential form.

Select **API** to create a read-only token for `/api/v1`. Use the same authorization header with GET requests to `/bookmarks`, `/subscriptions`, `/feed-items`, `/feed-items/{item_id}`, `/library`, `/library/{item_id}`, and `/organization/{kind}`. The OpenAPI schema at `/api/openapi.json` lists the filters for these endpoints.

For an external daily digest, use `list_feed_entries` with a bounded UTC time window, and paginate with the returned snapshot and cursor. Send the digest and its source links to `publish_entry` with a stable key such as `digest:2026-12-08`. Retries reuse the same article. Use `revise_entry` and the returned article ID when the text or citations need to change. Reader shows the publication as AI generated and preserves the original agent attribution. Reader Station records agent writes with their credential, target, and timestamp. OPML includes external subscriptions and the folder hierarchy.

Set `article.body_format` to `"markdown"` in `publish_entry` and `revise_entry` to format the body with Markdown. Each write defaults to `"plain"` when the field is omitted. Article detail returns the original `body` and its `body_format`. Reader supports headings, lists, quotes, emphasis, GFM pipe tables, and links with absolute HTTP or HTTPS destinations. Wide tables scroll within the article on narrow screens. Reader ignores raw HTML and loads inline images from the separate `images` field. Keep citations in `references` to show them in the Sources section.

For equations, use KaTeX-compatible LaTeX: `$$x^2$$` inline, or put opening and closing `$$` on their own lines around a display equation. A single `$` stays literal in prices such as `$4.40`. Unsupported equations show their source instead of hiding the content. Use the existing `images` field for static charts, with alt text and a caption in the article body. Do not send interactive widgets or scripts.

To include images, add `images` to the `article` argument of `publish_entry` or `revise_entry`. Each article can include up to 12 public HTTPS image URLs with optional alt text and placement.

```json
{"images": [{"url": "https://example.org/chart.png", "alt": "Daily traffic by source", "after_paragraph": 1}]}
```

Use `after_paragraph: 0` to show an image above the text, or `1` to place it after the first paragraph. Separate paragraphs with blank lines. The first image supplies the thumbnail for readers who enable list images. The browser loads the image from its host. Omit `images` on revision to keep the current images, or send `[]` to remove them. The API returns `images` in article detail and `thumbnail_url` in feed lists.

For a generated image, call `upload_feed_image` with the virtual feed’s `subscription_id` and the file’s standard base64 in `data_base64`. Use a still PNG, JPEG, or WebP up to 4 MiB and 4096 pixels per side. The server stores a PNG in private storage and returns `image_id`. Retrying the same file in the same feed reuses that ID. Attach the image alongside any public URLs using the existing `images` list.

```json
{"images": [{"image_id": "b4a2c121-a343-48a8-9d6e-b2f1f3e524cd", "alt": "Daily traffic by source", "after_paragraph": 1}]}
```

An upload can be reused in articles in its feed. Only readers of an article can load the image attached to it. The token API returns a path under `/api/v1` that accepts the same read token as the article request. Feeds backups include attached images. Deleting the virtual feed schedules removal of its private uploads.

An optional legacy read-only bootstrap credential works independently of application keys. Use a token between 32 and 256 ASCII characters. In OIDC mode, supply the exact subject from your issuer.

| Runtime | Token | OIDC subject |
| --- | --- | --- |
| Compose | `READER_MCP_BOOTSTRAP_TOKEN` | `READER_MCP_ACCOUNT_SUBJECT` |
| Direct container | `MCP_BOOTSTRAP_TOKEN` | `MCP_ACCOUNT_SUBJECT` |
| Helm | `mcp.existingSecret` with key `token` | `mcp.accountSubject` |

Remove the bootstrap token and recreate the web container or roll the web deployment to revoke it.

## Update the shared catalog

Use `PUT /api/feed-catalog` with a dedicated bearer token of at least 32 characters. Configure `READER_FEED_CATALOG_TOKEN` in Compose, `FEED_CATALOG_TOKEN` when running the web process directly, or `feedCatalog.existingSecret` in Helm using a secret with the key `token`. Catalog maintenance uses its own credential. Search with `GET /api/feed-catalog?q=markets&limit=25&offset=0` from an authenticated Reader Station session.

Send up to 100 URLs in each of the `upsert` and `remove` arrays per request. Apply updates by feed URL. Lower `priority` values appear first among otherwise equal matches. Validate publisher URLs before submitting them. Reader Station validates URL format on catalog writes and checks feed content through its normal worker when discovering or polling. Catalog edits leave existing subscriptions and their settings in place.

```json
{
  "upsert": [{
    "url": "https://example.com/atom.xml",
    "website": "https://example.com/",
    "name": "Example Engineering",
    "description": "Technical articles and product updates.",
    "keywords": ["technology", "engineering"],
    "kind": "atom",
    "priority": 100
  }],
  "remove": []
}
```

Save the update as `catalog-update.json` and send it from your maintenance job. Pass the token through the job’s secret store.

```sh
curl --fail-with-body --request PUT "$READER_URL/api/feed-catalog" \
  --header "Authorization: Bearer $FEED_CATALOG_TOKEN" \
  --header "Content-Type: application/json" --data-binary @catalog-update.json
```
