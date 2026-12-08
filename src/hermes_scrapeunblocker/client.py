"""HTTP client for the ScrapeUnblocker API (`POST /serpApi`, `POST /getPageSource`).

Both endpoints take their parameters in the query string; the API key goes in the
`X-ScrapeUnblocker-Key` header. Docs: https://docs.scrapeunblocker.com
"""

from __future__ import annotations

import platform
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import __version__

API_BASE_URL = "https://api.scrapeunblocker.com"
API_KEY_ENV = "SCRAPEUNBLOCKER_API_KEY"
SIGNUP_URL = "https://www.scrapeunblocker.com/?utm_source=hermes&utm_medium=integration&utm_campaign=hermes-plugin"
MAX_SEARCH_RESULTS = 20
# One Google results page carries about ten organic results.
RESULTS_PER_PAGE = 10
SEARCH_TIMEOUT_SECONDS = 60.0
# full_urls waits for Google to hand out every result's link: up to about 40 s more.
SEARCH_FULL_URLS_TIMEOUT_SECONDS = 100.0

_ERROR_TEXT_MAX_CHARS = 300


class ScrapeUnblockerError(RuntimeError):
    """An API error with a message safe to show the agent. It never contains the API key."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


def user_agent() -> str:
    """The User-Agent the API uses to count calls per integration."""
    return f"hermes-scrapeunblocker/{__version__} (hermes; python {platform.python_version()})"


def headers(api_key: str) -> dict[str, str]:
    return {"X-ScrapeUnblocker-Key": api_key, "User-Agent": user_agent()}


def _body_text(response: httpx.Response) -> str:
    try:
        text = response.text
    except (UnicodeDecodeError, httpx.ResponseNotRead):
        return ""
    text = " ".join(text.split())
    if len(text) > _ERROR_TEXT_MAX_CHARS:
        text = text[:_ERROR_TEXT_MAX_CHARS] + "..."
    return text


# `X-SU-Error-Code` on a 403: URLs the API does not fetch at all, so retrying will not help.
_REFUSED_TARGETS = {
    "restricted_target": "a login, authentication or payment page",
    "government_target": "a government site",
    "secret_file_target": "a secret or server configuration file",
    "ip_target": "a bare IP address rather than a domain name",
    "crawler_only_target": "a URL the site serves only to the search-engine crawlers it verifies",
    "restricted_action": "a step that fills a password or payment-card field",
}


def describe_api_error(status: int, body: str, *, deny_reason: str = "", error_code: str = "") -> str:
    """Turn a failed API response into a message the agent (and the user) can act on.

    The API's own text is kept where it already says what to do (missing key, quota):
    it names both the free sign-up and the agent store.
    """
    if status in (400, 401, 402) and _is_account_error(body):
        tail = f" {body}" if body else ""
        return f"ScrapeUnblocker API refused the key ({status}).{tail} Set {API_KEY_ENV} with `hermes tools`."
    if status == 400 and "cannot be resolved" in body.lower():
        return "The site's domain name does not resolve (400). Check the URL."
    if status == 401:
        return f"ScrapeUnblocker API rejected the API key (401). Check {API_KEY_ENV}; get a key at {SIGNUP_URL}"
    if status == 402:
        return f"ScrapeUnblocker plan limit reached (402). {body}".strip()
    if status == 403 and error_code == "key_suspended":
        return "The ScrapeUnblocker API key is suspended (403). Contact support@scrapeunblocker.com."
    if status == 403 and error_code in _REFUSED_TARGETS:
        return (
            f"ScrapeUnblocker does not fetch {_REFUSED_TARGETS[error_code]} (403 {error_code}, not billed). "
            "Retrying will not change this."
        )
    if status == 403:
        return "The page is behind bot protection that ScrapeUnblocker did not get through this time (403, not billed)."
    if status == 429:
        reason = f" ({deny_reason})" if deny_reason else ""
        return (
            f"ScrapeUnblocker rate limit reached{reason} (429): the plan's concurrent request limit is in use. "
            "Try again when the other requests finish."
        )
    if status == 523:
        return "The site did not answer from any exit (523, not billed). It may be down; try again later."
    if status >= 500:
        detail = f": {body}" if body else ""
        return f"ScrapeUnblocker could not complete the request ({status}, not billed){detail}. Try again."
    detail = f": {body}" if body else ""
    return f"ScrapeUnblocker API error {status}{detail}"


def _is_account_error(body: str) -> bool:
    lowered = body.lower()
    return any(
        marker in lowered
        for marker in ("missing x-scrapeunblocker-key", "no valid subscription", "quota exceeded", "sign up")
    )


def error_from_response(response: httpx.Response) -> ScrapeUnblockerError:
    message = describe_api_error(
        response.status_code,
        _body_text(response),
        deny_reason=response.headers.get("x-su-deny-reason", ""),
        error_code=response.headers.get("x-su-error-code", "").strip().lower(),
    )
    return ScrapeUnblockerError(message, response.status_code)


def _hostname(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def _is_unresolved(url: str, displayed_url: str) -> bool:
    """Whether a result's `url` stands in for a page Google has not given out yet.

    Google hands out a results page's links a few at a time. Until a result's link
    comes, the API returns the site's root (or Google's redirect link) as its `url`,
    while the breadcrumb under the title still names the deeper page
    ("en.wikipedia.org > wiki > Vilnius", with a U+203A separator).
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if host in ("google.com", "www.google.com") and parts.path in ("/goto", "/url"):
        return True
    at_root = parts.path in ("", "/") and not parts.query
    return at_root and "›" in displayed_url


def organic_hits(serp: Any, limit: int) -> list[dict[str, Any]]:
    """Organic results in Hermes's search shape: title, url, description, position."""
    items = serp.get("organic") if isinstance(serp, dict) else None
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or not url.lower().startswith(("http://", "https://")) or url in seen:
            continue
        seen.add(url)
        description = str(item.get("description") or "")
        displayed = str(item.get("displayedUrl") or "")
        if _is_unresolved(url, displayed):
            note = f"(Google shows this result as {displayed}; the URL above is only its site.)"
            description = f"{description} {note}".strip()
        hits.append(
            {
                "title": str(item.get("title") or _hostname(url) or url),
                "url": url,
                "description": description,
                "position": len(hits) + 1,
            }
        )
        if len(hits) >= limit:
            break
    return hits


def search_google(
    api_key: str, query: str, limit: int, *, country: str | None = None, full_urls: bool = False
) -> list[dict[str, Any]]:
    """`POST /serpApi`: Google's organic results for ``query``."""
    params: dict[str, Any] = {"keyword": query, "pages_to_check": 1 if limit <= RESULTS_PER_PAGE else 2}
    if country:
        params["proxy_country"] = country
    if full_urls:
        params["full_urls"] = "true"
    timeout = SEARCH_FULL_URLS_TIMEOUT_SECONDS if full_urls else SEARCH_TIMEOUT_SECONDS
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(f"{API_BASE_URL}/serpApi", params=params, headers=headers(api_key))
    except httpx.TimeoutException:
        raise ScrapeUnblockerError("ScrapeUnblocker search timed out. Try again.", 504) from None
    except httpx.RequestError as exc:
        raise ScrapeUnblockerError(f"Could not reach the ScrapeUnblocker API ({type(exc).__name__}).", 0) from None
    if response.status_code != 200:
        raise error_from_response(response)
    try:
        serp = response.json()
    except ValueError:
        raise ScrapeUnblockerError("ScrapeUnblocker search returned a response that is not JSON.", 502) from None
    return organic_hits(serp, limit)


async def fetch_markdown(
    client: httpx.AsyncClient,
    api_key: str,
    url: str,
    *,
    country: str | None,
    main_content_only: bool,
    timeout: float,
) -> tuple[str, int | None]:
    """`POST /getPageSource?markdown=true` for one page.

    Returns ``(markdown, origin_status)``. ``origin_status`` is the site's own HTTP
    status when it answered with an error page (404, 410, 5xx), else None.
    """
    params: dict[str, Any] = {"url": url, "markdown": "true"}
    if not main_content_only:
        params["main_content_only"] = "false"
    if country:
        params["proxy_country"] = country
    try:
        response = await client.post(
            f"{API_BASE_URL}/getPageSource", params=params, headers=headers(api_key), timeout=timeout
        )
    except httpx.TimeoutException:
        raise ScrapeUnblockerError(f"ScrapeUnblocker did not finish {url} in time. Try again.", 504) from None
    except httpx.RequestError as exc:
        raise ScrapeUnblockerError(f"Could not reach the ScrapeUnblocker API ({type(exc).__name__}).", 0) from None
    origin = _origin_status(response)
    if response.status_code == 200 or (origin is not None and response.status_code == origin):
        return response.text, origin
    raise error_from_response(response)


def _origin_status(response: httpx.Response) -> int | None:
    value = response.headers.get("x-origin-status", "")
    try:
        status = int(value)
    except ValueError:
        return None
    return status if status >= 400 else None
