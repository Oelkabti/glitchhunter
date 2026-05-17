"""
Base scraper utilities shared by all retailer scrapers.
"""
from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from typing import Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

# ─── Data model ───────────────────────────────────────────────────────────────

@dataclass
class RawListing:
    """Normalised listing returned by every scraper."""
    retailer: str
    external_id: str
    raw_title: str
    price: float
    normal_price: float          # list / was price when available
    in_stock: bool
    url: str
    brand: str = ""
    model_number: str = ""
    upc: str = ""
    category: str = ""
    condition: str = "new"
    seller: str = ""             # marketplace seller name; empty = sold by retailer
    image_url: str = ""
    msrp: Optional[float] = None


# ─── HTTP client factory ──────────────────────────────────────────────────────

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0",
]


def make_client(base_url: str = "", headers: dict = None, timeout: float = 15.0) -> httpx.AsyncClient:
    ua = random.choice(USER_AGENTS)
    default_headers = {
        "User-Agent": ua,
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if headers:
        default_headers.update(headers)
    return httpx.AsyncClient(
        base_url=base_url,
        headers=default_headers,
        timeout=timeout,
        follow_redirects=True,
    )


# ─── Retry decorator ─────────────────────────────────────────────────────────

def with_retries(func):
    """Wrap an async function with exponential-backoff retries on HTTP errors."""
    return retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
    )(func)


# ─── Rate limiting helper ─────────────────────────────────────────────────────

async def polite_delay(min_s: float = 1.0, max_s: float = 3.0) -> None:
    """Random sleep to avoid hammering APIs."""
    await asyncio.sleep(random.uniform(min_s, max_s))
