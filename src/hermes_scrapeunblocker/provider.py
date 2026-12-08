"""Hermes web search and extraction backed by the ScrapeUnblocker API."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from typing import Any

import httpx
from agent.web_search_provider import WebSearchProvider, get_provider_env

from .client import (
    API_KEY_ENV,
    MAX_SEARCH_RESULTS,
    SIGNUP_URL,
    ScrapeUnblockerError,
    fetch_markdown,
    search_google,
)

logger = logging.getLogger(__name__)

PROVIDER_NAME = "scrapeunblocker"
# Hermes cancels a whole extract() dispatch after `web.extract_timeout` (120 s by default);
# finish a little earlier so each page reports its own error instead of a blanket timeout.
EXTRACT_DEADLINE_SECONDS = 110.0
# Pages fetched at once, kept within the smallest plan's concurrent request limit.
EXTRACT_CONCURRENCY = 5
# A 429 means the plan's concurrent requests are all in use: wait once, then try again.
RATE_LIMIT_RETRY_SECONDS = 3.0
_COUNTRY_CODE = re.compile(r"^[A-Za-z]{2}$")

# Reads one of this plugin's settings (`plugins.entries.scrapeunblocker.settings.<key>`).
SettingReader = Callable[[str, Any], Any]


def _no_settings(key: str, default: Any = None) -> Any:
    return default


def missing_key_error() -> str:
    # Hermes cuts a failed backend's error to 300 characters when it serves the call from its
    # free tier instead, and that cut copy is what the agent reads: keep both ways to a key inside it.
    return (
        f"{API_KEY_ENV} is not set. Sign up free (500 requests): {SIGNUP_URL} "
        "AI agent? With your user's OK, get a key at https://agents.scrapeunblocker.com "
        "Then add it with `hermes tools`."
    )


def origin_error(status: int) -> str:
    """Hermes reads `HTTP <status> from origin` as the page's own answer, not a backend failure."""
    return f"HTTP {status} from origin"


def title_from_markdown(markdown: str) -> str:
    for line in markdown.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


class ScrapeUnblockerWebSearchProvider(WebSearchProvider):
    """Google search and any page as Markdown through the ScrapeUnblocker API."""

    def __init__(self, settings: SettingReader = _no_settings) -> None:
        self._settings = settings

    @property
    def name(self) -> str:
        return PROVIDER_NAME

    @property
    def display_name(self) -> str:
        return "ScrapeUnblocker"

    def is_available(self) -> bool:
        """True when a key is configured. No network call."""
        return bool(get_provider_env(API_KEY_ENV))

    def supports_search(self) -> bool:
        return True

    def supports_extract(self) -> bool:
        return True

    def _country(self) -> tuple[str | None, str | None]:
        """The configured country as ``(code, None)``, or ``(None, error)`` when it is not a country code."""
        value = self._settings("country", "")
        if not value:
            return None, None
        if not isinstance(value, str) or not _COUNTRY_CODE.match(value.strip()):
            return None, f"ScrapeUnblocker country setting must be a two-letter country code such as US, not {value!r}."
        return value.strip().upper(), None

    def search(self, query: str, limit: int = 5) -> dict[str, Any]:
        query = str(query or "").strip()
        if not query:
            return {"success": False, "error": "Search query must not be empty"}
        api_key = get_provider_env(API_KEY_ENV)
        if not api_key:
            return {"success": False, "error": missing_key_error()}
        country, country_error = self._country()
        if country_error:
            return {"success": False, "error": country_error}
        try:
            count = max(1, min(int(limit), MAX_SEARCH_RESULTS))
        except (TypeError, ValueError):
            count = 5
        full_urls = self._settings("full_urls", False) is True
        try:
            hits = search_google(api_key, query, count, country=country, full_urls=full_urls)
        except ScrapeUnblockerError as exc:
            logger.warning("ScrapeUnblocker search failed (HTTP %s)", exc.status)
            return {"success": False, "error": str(exc)}
        logger.info("ScrapeUnblocker search returned %d result(s)", len(hits))
        return {"success": True, "data": {"web": hits}}

    async def extract(self, urls: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        """Fetch each URL as Markdown, in parallel, keeping the input order and per-URL errors.

        Hermes has already refused private and internal addresses before calling this.
        """
        if not urls:
            return []
        api_key = get_provider_env(API_KEY_ENV)
        if not api_key:
            return [{"url": url, "title": "", "content": "", "error": missing_key_error()} for url in urls]
        country, country_error = self._country()
        if country_error:
            return [{"url": url, "title": "", "content": "", "error": country_error} for url in urls]
        main_content_only = self._settings("main_content_only", True) is not False
        deadline = time.monotonic() + EXTRACT_DEADLINE_SECONDS
        gate = asyncio.Semaphore(EXTRACT_CONCURRENCY)

        def remaining() -> float:
            return max(1.0, deadline - time.monotonic())

        async def fetch(client: httpx.AsyncClient, url: str) -> tuple[str, int | None]:
            try:
                return await fetch_markdown(
                    client, api_key, url, country=country, main_content_only=main_content_only, timeout=remaining()
                )
            except ScrapeUnblockerError as exc:
                if exc.status != 429 or remaining() <= RATE_LIMIT_RETRY_SECONDS + 5:
                    raise
            await asyncio.sleep(RATE_LIMIT_RETRY_SECONDS)
            return await fetch_markdown(
                client, api_key, url, country=country, main_content_only=main_content_only, timeout=remaining()
            )

        async def extract_one(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
            async with gate:
                try:
                    markdown, origin_status = await fetch(client, url)
                except ScrapeUnblockerError as exc:
                    return {"url": url, "title": "", "content": "", "error": str(exc)}
            title = title_from_markdown(markdown)
            entry: dict[str, Any] = {
                "url": url,
                "title": title,
                "content": markdown,
                "raw_content": markdown,
                "metadata": {"sourceURL": url, "title": title},
            }
            if origin_status is not None:
                entry["metadata"]["statusCode"] = origin_status
                entry["error"] = origin_error(origin_status)
            elif not markdown.strip():
                entry["error"] = f"No content returned for {url}."
            return entry

        async with httpx.AsyncClient() as client:
            return list(await asyncio.gather(*(extract_one(client, url) for url in urls)))

    def get_setup_schema(self) -> dict[str, Any]:
        return {
            "name": "ScrapeUnblocker",
            "badge": "paid",
            "tag": "Google search and any page as Markdown, including pages that block bots (403, captcha).",
            "env_vars": [{"key": API_KEY_ENV, "prompt": "ScrapeUnblocker API key", "url": SIGNUP_URL}],
        }
