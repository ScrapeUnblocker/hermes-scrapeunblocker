from __future__ import annotations

import httpx
import pytest

SERP = {
    "organic": [
        {"title": "One", "url": "https://one.example/", "description": "first", "displayedUrl": "https://one.example"},
        {"title": "Two", "url": "https://two.example/page", "description": "second"},
    ]
}


def settings(values: dict):
    return lambda key, default=None: values.get(key, default)


def test_identity_and_capabilities(provider_module, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_module.ScrapeUnblockerWebSearchProvider()
    assert provider.name == "scrapeunblocker"
    assert provider.display_name == "ScrapeUnblocker"
    assert provider.supports_search() and provider.supports_extract()
    assert provider.is_available() is False
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "  k  ")
    assert provider.is_available() is True


def test_setup_schema_points_at_sign_up(provider_module) -> None:
    schema = provider_module.ScrapeUnblockerWebSearchProvider().get_setup_schema()
    assert schema["env_vars"][0]["key"] == "SCRAPEUNBLOCKER_API_KEY"
    assert schema["env_vars"][0]["url"].startswith("https://www.scrapeunblocker.com/")


def test_search_without_key_says_where_to_get_one(provider_module, fake_api) -> None:
    requests = fake_api(lambda request: httpx.Response(200, json=SERP))
    result = provider_module.ScrapeUnblockerWebSearchProvider().search("q")
    assert result["success"] is False
    assert "SCRAPEUNBLOCKER_API_KEY" in result["error"]
    assert "agents.scrapeunblocker.com" in result["error"]
    assert requests == []


def test_search_success_shape(provider_module, fake_api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "k")
    requests = fake_api(lambda request: httpx.Response(200, json=SERP))
    provider = provider_module.ScrapeUnblockerWebSearchProvider(settings({"country": "de", "full_urls": True}))
    result = provider.search("hermes agent", limit=1)
    assert result == {
        "success": True,
        "data": {"web": [{"title": "One", "url": "https://one.example/", "description": "first", "position": 1}]},
    }
    assert requests[0].url.params["proxy_country"] == "DE"
    assert requests[0].url.params["full_urls"] == "true"


@pytest.mark.parametrize("limit", ["x", None])
def test_search_with_a_bad_limit_falls_back(provider_module, fake_api, monkeypatch, limit) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "k")
    fake_api(lambda request: httpx.Response(200, json=SERP))
    result = provider_module.ScrapeUnblockerWebSearchProvider().search("q", limit=limit)
    assert result["success"] is True


def test_search_rejects_an_empty_query_and_a_bad_country(provider_module, monkeypatch) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "k")
    assert provider_module.ScrapeUnblockerWebSearchProvider().search("  ")["success"] is False
    bad = provider_module.ScrapeUnblockerWebSearchProvider(settings({"country": "Germany"}))
    result = bad.search("q")
    assert result["success"] is False and "two-letter" in result["error"]


def test_search_api_error_is_a_failure_envelope(provider_module, fake_api, monkeypatch) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "k")
    fake_api(lambda request: httpx.Response(402, text="Quota exceeded Sign up free"))
    result = provider_module.ScrapeUnblockerWebSearchProvider().search("q")
    assert result["success"] is False
    assert "Quota exceeded" in result["error"]


async def test_extract_keeps_order_and_reports_each_page(provider_module, fake_api, monkeypatch) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "k")

    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url.params["url"]
        if url.endswith("/ok"):
            return httpx.Response(200, text="intro\n\n# Page title\n\nBody text.")
        if url.endswith("/gone"):
            return httpx.Response(404, text="# Not found", headers={"X-Origin-Status": "404"})
        if url.endswith("/empty"):
            return httpx.Response(200, text="   ")
        return httpx.Response(403, text="Blocked by bot protection.")

    fake_api(handler)
    urls = ["https://a.example/ok", "https://a.example/gone", "https://a.example/blocked", "https://a.example/empty"]
    results = await provider_module.ScrapeUnblockerWebSearchProvider().extract(urls, format="markdown")
    assert [r["url"] for r in results] == urls

    ok, gone, blocked, empty = results
    assert ok["title"] == "Page title"
    assert ok["content"] == ok["raw_content"] == "intro\n\n# Page title\n\nBody text."
    assert ok["metadata"] == {"sourceURL": urls[0], "title": "Page title"}
    assert "error" not in ok

    assert gone["error"] == "HTTP 404 from origin"
    assert gone["content"] == "# Not found"
    assert gone["metadata"]["statusCode"] == 404

    assert "not billed" in blocked["error"] and blocked["content"] == ""
    assert "No content" in empty["error"]


async def test_extract_without_key(provider_module, fake_api) -> None:
    requests = fake_api(lambda request: httpx.Response(200, text="x"))
    results = await provider_module.ScrapeUnblockerWebSearchProvider().extract(["https://a.example/"])
    assert "SCRAPEUNBLOCKER_API_KEY" in results[0]["error"]
    assert requests == []
    assert await provider_module.ScrapeUnblockerWebSearchProvider().extract([]) == []


async def test_extract_settings_reach_the_api(provider_module, fake_api, monkeypatch) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "k")
    requests = fake_api(lambda request: httpx.Response(200, text="# T"))
    provider = provider_module.ScrapeUnblockerWebSearchProvider(settings({"country": "us", "main_content_only": False}))
    await provider.extract(["https://a.example/"])
    params = requests[0].url.params
    assert params["proxy_country"] == "US"
    assert params["main_content_only"] == "false"


async def test_extract_retries_once_after_a_rate_limit(provider_module, fake_api, monkeypatch) -> None:
    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "k")
    monkeypatch.setattr(provider_module, "RATE_LIMIT_RETRY_SECONDS", 0.01)
    answers = iter([httpx.Response(429, text=""), httpx.Response(200, text="# Later")])
    requests = fake_api(lambda request: next(answers))
    results = await provider_module.ScrapeUnblockerWebSearchProvider().extract(["https://a.example/"])
    assert results[0]["title"] == "Later"
    assert len(requests) == 2


async def test_extract_runs_at_most_five_pages_at_once(provider_module, monkeypatch) -> None:
    import asyncio

    monkeypatch.setenv("SCRAPEUNBLOCKER_API_KEY", "k")
    state = {"now": 0, "peak": 0}

    async def slow_handler(request: httpx.Request) -> httpx.Response:
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.01)
        state["now"] -= 1
        return httpx.Response(200, text="# P")

    transport = httpx.MockTransport(slow_handler)
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real(transport=transport, **kwargs))
    urls = [f"https://a.example/{i}" for i in range(12)]
    results = await provider_module.ScrapeUnblockerWebSearchProvider().extract(urls)
    assert len(results) == 12
    assert state["peak"] == provider_module.EXTRACT_CONCURRENCY == 5


def test_missing_key_message_fits_hermes_300_character_cut(provider_module) -> None:
    message = provider_module.missing_key_error()
    assert len(message) <= 300
    assert "agents.scrapeunblocker.com" in message
    assert "SCRAPEUNBLOCKER_API_KEY" in message
