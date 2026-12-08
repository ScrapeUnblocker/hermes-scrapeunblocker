# ScrapeUnblocker for Hermes Agent

Web search and page extraction backend for [Hermes Agent](https://github.com/NousResearch/hermes-agent).
It gives the agent's built-in `web_search` and `web_extract` tools:

- **Google results**: titles, URLs and snippets of the organic results, from any country you choose.
- **Any page as clean Markdown**: rendered in a real browser, so JavaScript-heavy pages come back with their
  content, and pages that answer plain HTTP clients with `403`, `429` or a captcha still come back as
  pages. Main content only by default: no navigation, header, footer or sidebars.

Failed requests are free: a page we could not get, a timeout or an error on our side is not billed.

## Install

```bash
hermes plugins install https://github.com/ScrapeUnblocker/hermes-scrapeunblocker --enable
```

Get an API key: [sign up free](https://www.scrapeunblocker.com/?utm_source=hermes&utm_medium=integration&utm_campaign=hermes-plugin)
(500 requests to start), then pick ScrapeUnblocker for web search and extract:

```bash
hermes tools          # Web Search & Extract -> ScrapeUnblocker, paste the key
```

or set it yourself:

```bash
echo 'SCRAPEUNBLOCKER_API_KEY=your-key' >> ~/.hermes/.env
hermes config set web.search_backend scrapeunblocker
hermes config set web.extract_backend scrapeunblocker
```

You can use ScrapeUnblocker for one of the two only, for example keep a free search backend and send
`web_extract` here:

```bash
hermes config set web.extract_backend scrapeunblocker
```

## Settings

`hermes plugins config scrapeunblocker`, or `hermes config set plugins.entries.scrapeunblocker.settings.<name> <value>`:

| Setting | Default | What it does |
|---|---|---|
| `country` | empty | Two-letter country code (`US`, `DE`, `GB`...). Searches Google and loads pages from that country. Empty means any country. |
| `main_content_only` | `true` | Keep only the page's main content in the Markdown. `false` returns the whole page. |
| `full_urls` | `false` | Wait until Google gives out every search result's real URL. Same price, up to about 40 seconds slower. When off, a result whose link Google has not given out yet carries its site's home page as the URL, and its description says which page Google shows. |

## What the agent sees

- `web_search` returns up to 20 results. A search is one request; more than 10 results is two (one per
  Google results page).
- `web_extract` returns each page as Markdown, up to 5 pages at a time, each billed as one request.
  The page title is its first `#` heading.
- When the site itself answers that a page does not exist (`404`, `410`) or with its own error page, the
  page comes back with the error `HTTP <status> from origin` and the site's page as content. These are
  billed: the site was reached, and asking again will not change the answer.
- Blocks (`403`), timeouts and errors on our side are not billed, and their errors say so, so the agent
  can decide to try again.

## Pricing

Pay only for successful requests. See [pricing](https://www.scrapeunblocker.com/pricing?utm_source=hermes&utm_medium=integration&utm_campaign=hermes-plugin).
If the key runs out of requests, the error tells the agent where to get more.

## What this plugin sends where

- Every search query and every URL to extract is sent to the ScrapeUnblocker API at
  `api.scrapeunblocker.com` with your `SCRAPEUNBLOCKER_API_KEY`. ScrapeUnblocker loads the pages from
  its own servers and proxies, and each successful call uses paid requests from your account.
- Requests carry a `User-Agent` naming the plugin and Python versions
  (`hermes-scrapeunblocker/0.1.0 (hermes; python 3.12.3)`), so we can count calls per integration.
- No telemetry, no stored credentials (the key is read through Hermes), no files written, no shell
  commands, no background processes, no self-update.

## Development

```bash
uv sync --dev
uv run ruff check . && uv run ruff format --check .
uv run pytest                                            # unit tests, no network
SCRAPEUNBLOCKER_API_KEY=... uv run pytest -m live        # calls the real API
hermes plugins validate . --install-deps                 # the catalog's admission checks
```

## Links

- [ScrapeUnblocker](https://www.scrapeunblocker.com/?utm_source=hermes&utm_medium=integration&utm_campaign=hermes-plugin)
- [API docs](https://docs.scrapeunblocker.com)
- [Issues](https://github.com/ScrapeUnblocker/hermes-scrapeunblocker/issues)

MIT License.
