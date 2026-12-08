from __future__ import annotations

import httpx
import pytest

SERP = {
    "organic": [
        {
            "title": "Vilnius",
            "url": "https://en.wikipedia.org/wiki/Vilnius",
            "description": "Capital.",
            "displayedUrl": "https://en.wikipedia.org › wiki › Vilnius",
        },
        {
            "title": "Go Vilnius",
            "url": "https://www.govilnius.lt/",
            "description": "City site.",
            "displayedUrl": "https://www.govilnius.lt › visit",
        },
        {
            "title": "Root site",
            "url": "https://example.com/",
            "description": "Home.",
            "displayedUrl": "https://example.com",
        },
        {"title": "Duplicate", "url": "https://en.wikipedia.org/wiki/Vilnius", "description": "again"},
        {"title": "Not a link", "url": "javascript:void(0)"},
        "junk",
    ]
}


def test_organic_hits_keeps_order_skips_junk_and_renumbers(client_module) -> None:
    hits = client_module.organic_hits(SERP, 10)
    assert [hit["url"] for hit in hits] == [
        "https://en.wikipedia.org/wiki/Vilnius",
        "https://www.govilnius.lt/",
        "https://example.com/",
    ]
    assert [hit["position"] for hit in hits] == [1, 2, 3]
    assert list(hits[0]) == ["title", "url", "description", "position"]


def test_organic_hits_notes_results_that_carry_only_their_site(client_module) -> None:
    hits = client_module.organic_hits(SERP, 10)
    assert "Google shows this result as https://www.govilnius.lt › visit" in hits[1]["description"]
    assert hits[0]["description"] == "Capital."
    assert hits[2]["description"] == "Home."


def test_organic_hits_respects_the_limit_and_bad_input(client_module) -> None:
    assert len(client_module.organic_hits(SERP, 1)) == 1
    assert client_module.organic_hits({"organic": None}, 5) == []
    assert client_module.organic_hits("not a dict", 5) == []


def test_search_sends_query_string_params_and_key(client_module, fake_api) -> None:
    requests = fake_api(lambda request: httpx.Response(200, json=SERP))
    hits = client_module.search_google("secret-key", "vilnius", 15, country="DE", full_urls=True)
    assert len(hits) == 3
    request = requests[0]
    assert request.method == "POST"
    assert request.url.path == "/serpApi"
    assert request.url.params["keyword"] == "vilnius"
    assert request.url.params["pages_to_check"] == "2"
    assert request.url.params["proxy_country"] == "DE"
    assert request.url.params["full_urls"] == "true"
    assert request.headers["X-ScrapeUnblocker-Key"] == "secret-key"
    assert request.headers["User-Agent"].startswith("hermes-scrapeunblocker/")
    assert request.content == b""


def test_search_with_default_settings_asks_for_one_page(client_module, fake_api) -> None:
    requests = fake_api(lambda request: httpx.Response(200, json=SERP))
    client_module.search_google("k", "vilnius", 5)
    params = requests[0].url.params
    assert params["pages_to_check"] == "1"
    assert "proxy_country" not in params and "full_urls" not in params


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (
            400,
            "Missing x-scrapeunblocker-key Sign up free (500 requests): https://www.scrapeunblocker.com",
            "Sign up free",
        ),
        (
            401,
            "No valid subscription Sign up free (500 requests): https://www.scrapeunblocker.com",
            "No valid subscription",
        ),
        (402, "Quota exceeded Sign up free (500 requests): https://www.scrapeunblocker.com", "Quota exceeded"),
        (401, "Unauthorized", "rejected the API key"),
        (400, "Hostname cannot be resolved", "does not resolve"),
        (403, "Blocked by bot protection.", "not billed"),
        (429, "", "concurrent request limit"),
        (523, "Origin unreachable", "may be down"),
        (502, "", "not billed"),
        (422, "markdown cannot be combined", "422: markdown cannot be combined"),
    ],
)
def test_api_errors_tell_the_agent_what_to_do(client_module, status, body, expected) -> None:
    message = client_module.describe_api_error(status, body)
    assert expected in message


def test_403_names_urls_the_api_does_not_fetch(client_module, fake_api) -> None:
    fake_api(lambda request: httpx.Response(403, text="Forbidden", headers={"X-SU-Error-Code": "government_target"}))
    with pytest.raises(client_module.ScrapeUnblockerError) as caught:
        client_module.search_google("k", "q", 5)
    assert "government site" in str(caught.value)
    assert "Retrying will not change" in str(caught.value)
    suspended = client_module.describe_api_error(403, "", error_code="key_suspended")
    assert "suspended" in suspended


def test_account_errors_name_the_key_variable(client_module) -> None:
    message = client_module.describe_api_error(400, "Missing x-scrapeunblocker-key")
    assert "SCRAPEUNBLOCKER_API_KEY" in message


def test_search_error_never_contains_the_key(client_module, fake_api) -> None:
    fake_api(lambda request: httpx.Response(401, text="Unauthorized"))
    with pytest.raises(client_module.ScrapeUnblockerError) as caught:
        client_module.search_google("super-secret-key", "q", 5)
    assert caught.value.status == 401
    assert "super-secret-key" not in str(caught.value)


def test_search_network_error_is_reported_without_details(client_module, fake_api) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom with super-secret-key", request=request)

    fake_api(fail)
    with pytest.raises(client_module.ScrapeUnblockerError) as caught:
        client_module.search_google("super-secret-key", "q", 5)
    assert "ConnectError" in str(caught.value)
    assert "super-secret-key" not in str(caught.value)


def test_search_rejects_a_non_json_body(client_module, fake_api) -> None:
    fake_api(lambda request: httpx.Response(200, text="<html>"))
    with pytest.raises(client_module.ScrapeUnblockerError):
        client_module.search_google("k", "q", 5)


async def test_fetch_markdown_returns_origin_status_for_dead_pages(client_module, fake_api) -> None:
    fake_api(lambda request: httpx.Response(404, text="# Not found", headers={"X-Origin-Status": "404"}))
    async with httpx.AsyncClient() as client:
        markdown, origin = await client_module.fetch_markdown(
            client, "k", "https://example.com/x", country=None, main_content_only=True, timeout=10
        )
    assert markdown == "# Not found"
    assert origin == 404


async def test_fetch_markdown_reports_origin_errors_served_as_200(client_module, fake_api) -> None:
    fake_api(lambda request: httpx.Response(200, text="oops", headers={"X-Origin-Status": "503"}))
    async with httpx.AsyncClient() as client:
        _, origin = await client_module.fetch_markdown(
            client, "k", "https://example.com/", country=None, main_content_only=True, timeout=10
        )
    assert origin == 503


async def test_fetch_markdown_params(client_module, fake_api) -> None:
    requests = fake_api(lambda request: httpx.Response(200, text="# Page"))
    async with httpx.AsyncClient() as client:
        markdown, origin = await client_module.fetch_markdown(
            client, "k", "https://example.com/a?b=1", country="US", main_content_only=False, timeout=10
        )
    assert (markdown, origin) == ("# Page", None)
    params = requests[0].url.params
    assert requests[0].url.path == "/getPageSource"
    assert params["url"] == "https://example.com/a?b=1"
    assert params["markdown"] == "true"
    assert params["main_content_only"] == "false"
    assert params["proxy_country"] == "US"


async def test_fetch_markdown_raises_on_a_block(client_module, fake_api) -> None:
    fake_api(lambda request: httpx.Response(403, text="Blocked by bot protection."))
    async with httpx.AsyncClient() as client:
        with pytest.raises(client_module.ScrapeUnblockerError) as caught:
            await client_module.fetch_markdown(
                client, "k", "https://example.com/", country=None, main_content_only=True, timeout=10
            )
    assert caught.value.status == 403
