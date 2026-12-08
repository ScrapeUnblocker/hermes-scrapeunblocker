"""ScrapeUnblocker web search and page extraction for Hermes Agent."""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__", "register"]


def register(ctx) -> None:
    """Register the ScrapeUnblocker web search and extract provider."""
    from .provider import ScrapeUnblockerWebSearchProvider

    ctx.register_web_search_provider(ScrapeUnblockerWebSearchProvider(settings=ctx.get_config))
