"""Calls the real API. Run with `SCRAPEUNBLOCKER_API_KEY=... pytest -m live`."""

from __future__ import annotations

import pytest
from conftest import LIVE_API_KEY

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not LIVE_API_KEY, reason="SCRAPEUNBLOCKER_API_KEY is not set"),
]


def test_live_search(provider_module, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", LIVE_API_KEY)
    result = provider_module.ScrapeUnblockerWebSearchProvider().search("hermes agent nous research", limit=5)
    assert result["success"] is True, result
    hits = result["data"]["web"]
    assert 1 <= len(hits) <= 5
    assert all(hit["url"].startswith("http") for hit in hits)


async def test_live_extract(provider_module, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", LIVE_API_KEY)
    urls = ["https://books.toscrape.com/", "https://www.wikipedia.org/this-page-does-not-exist-xyz"]
    ok, gone = await provider_module.ScrapeUnblockerWebSearchProvider().extract(urls)
    assert "error" not in ok, ok
    assert "All products" in ok["content"]
    assert gone["error"] == "HTTP 404 from origin"
