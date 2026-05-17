"""
Walmart scraper using the Walmart Open API (affiliate program).
Docs: https://developer.walmart.com/

Setup:
  1. Register at developer.walmart.com
  2. Create an app → copy Client ID + Client Secret into .env
  3. API covers product search, item lookup, price checks
"""
from __future__ import annotations

import base64
import time
from typing import Optional

import httpx

from config import settings
from .base import RawListing, make_client, with_retries, polite_delay

# Walmart Open API base
_BASE = "https://developer.api.walmart.com"
_TOKEN_URL = f"{_BASE}/api-proxy/service/identity/oauth/v1/token"
_SEARCH_URL = f"{_BASE}/api-proxy/service/affil/product/v2/search"
_ITEM_URL   = f"{_BASE}/api-proxy/service/affil/product/v2/items"

# Categories to monitor — map to Walmart taxonomy IDs
WATCH_CATEGORIES = {
    "Electronics":        "3944",
    "TVs":                "1060825",
    "Computers":          "3944_1089430",
    "Cell Phones":        "1105910",
    "Video Games":        "2636",
    "Headphones & Audio": "4527",
    "Cameras":            "4944",
    "Home Appliances":    "5427",
}

_token_cache: dict = {}


async def _get_access_token() -> str:
    """Fetch (or return cached) OAuth2 bearer token."""
    now = time.time()
    if _token_cache.get("expires_at", 0) > now + 60:
        return _token_cache["token"]

    credentials = base64.b64encode(
        f"{settings.walmart_client_id}:{settings.walmart_client_secret}".encode()
    ).decode()

    async with make_client() as client:
        resp = await client.post(
            _TOKEN_URL,
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
                "WM_CONSUMER.INTIMESTAMP": str(int(now * 1000)),
                "WM_SEC.KEY_VERSION": "1",
            },
            data={"grant_type": "client_credentials"},
        )
        resp.raise_for_status()
        data = resp.json()

    _token_cache["token"] = data["access_token"]
    _token_cache["expires_at"] = now + int(data.get("expires_in", 900))
    return _token_cache["token"]


def _parse_item(item: dict) -> Optional[RawListing]:
    """Convert a Walmart API item dict to a RawListing."""
    try:
        price = float(item.get("salePrice") or item.get("msrp") or 0)
        if price <= 0:
            return None

        msrp = float(item.get("msrp") or price)
        name = item.get("name", "")
        brand = item.get("brandName", "")
        model = item.get("modelNumber", "")
        upc = item.get("upc", "")
        category = item.get("categoryPath", "").split("/")[-1] if item.get("categoryPath") else ""
        url = item.get("productUrl", f"https://walmart.com/ip/{item.get('itemId')}")
        in_stock = item.get("availableOnline", False) and item.get("stock", "") != "Not available"

        return RawListing(
            retailer="walmart",
            external_id=str(item.get("itemId", "")),
            raw_title=name,
            price=price,
            normal_price=msrp,
            in_stock=in_stock,
            url=url,
            brand=brand,
            model_number=model,
            upc=upc,
            category=category,
            condition="new",
            seller="Walmart",
            msrp=msrp,
        )
    except (KeyError, TypeError, ValueError):
        return None


@with_retries
async def search_category(category_id: str, num_items: int = 100) -> list[RawListing]:
    """Fetch products from a Walmart category."""
    token = await _get_access_token()
    listings: list[RawListing] = []
    start = 1

    async with make_client(_BASE, {"Authorization": f"Bearer {token}"}) as client:
        while len(listings) < num_items:
            await polite_delay(0.5, 1.5)
            resp = await client.get(
                _SEARCH_URL,
                params={
                    "categoryId": category_id,
                    "start": start,
                    "numItems": min(25, num_items - len(listings)),
                    "responseGroup": "full",
                    "sortBy": "price",
                    "order": "ascending",  # cheap items first → glitches bubble up
                },
            )
            resp.raise_for_status()
            data = resp.json()
            items = data.get("items", [])
            if not items:
                break
            for item in items:
                listing = _parse_item(item)
                if listing:
                    listings.append(listing)
            start += len(items)
            if start > data.get("totalResults", 0):
                break

    return listings


@with_retries
async def lookup_item(item_id: str) -> Optional[RawListing]:
    """Look up a single Walmart item by ID."""
    token = await _get_access_token()
    async with make_client(_BASE, {"Authorization": f"Bearer {token}"}) as client:
        resp = await client.get(
            _ITEM_URL,
            params={"ids": item_id, "responseGroup": "full"},
        )
        resp.raise_for_status()
        items = resp.json().get("items", [])
    return _parse_item(items[0]) if items else None


async def run_full_scan() -> list[RawListing]:
    """Scan all watched categories on Walmart. Called by scheduler."""
    all_listings: list[RawListing] = []
    for name, cat_id in WATCH_CATEGORIES.items():
        listings = await search_category(cat_id, num_items=50)
        all_listings.extend(listings)
    return all_listings
