"""
Best Buy scraper using the Best Buy Developer API.
Docs: https://developer.bestbuy.com/

Setup:
  1. Register at developer.bestbuy.com
  2. Get your API key → add BESTBUY_API_KEY to .env
  3. Free tier: 5 requests/sec, 50k requests/day
"""
from __future__ import annotations

from typing import Optional

from config import settings
from .base import RawListing, make_client, with_retries, polite_delay

_BASE = "https://api.bestbuy.com/v1"

# Best Buy category IDs (from their taxonomy)
WATCH_CATEGORIES = {
    "Headphones":       "cat02015",
    "TVs":              "abcat0101000",
    "Laptops":          "abcat0502000",
    "Cell Phones":      "abcat0800000",
    "Cameras":          "abcat0400000",
    "Gaming Consoles":  "abcat0700000",
    "Smart Speakers":   "pcmcat246000050004",
    "Appliances":       "abcat0900000",
}

# Fields we care about — keeps response small
_FIELDS = ",".join([
    "sku", "name", "salePrice", "regularPrice", "msrp",
    "url", "categoryPath", "manufacturer", "modelNumber",
    "upc", "inStoreAvailability", "onlineAvailability",
    "condition", "marketplace", "marketplaceSellerName",
    "image",
])


def _parse_product(item: dict) -> Optional[RawListing]:
    try:
        price = float(item.get("salePrice") or 0)
        if price <= 0:
            return None

        regular = float(item.get("regularPrice") or item.get("msrp") or price)
        msrp    = float(item.get("msrp") or regular)
        in_stock = item.get("onlineAvailability", False)
        is_marketplace = item.get("marketplace", False)
        seller = item.get("marketplaceSellerName", "") if is_marketplace else "Best Buy"
        condition = "new" if item.get("condition", "").lower() in ("", "new") else "refurbished"

        # Derive category string from path list
        cat_path = item.get("categoryPath", [])
        category = cat_path[-1]["name"] if cat_path else ""

        return RawListing(
            retailer="bestbuy",
            external_id=str(item.get("sku", "")),
            raw_title=item.get("name", ""),
            price=price,
            normal_price=regular,
            in_stock=in_stock,
            url=item.get("url", ""),
            brand=item.get("manufacturer", ""),
            model_number=item.get("modelNumber", ""),
            upc=item.get("upc", ""),
            category=category,
            condition=condition,
            seller=seller,
            image_url=item.get("image", ""),
            msrp=msrp,
        )
    except (KeyError, TypeError, ValueError):
        return None


@with_retries
async def search_category(category_id: str, page_size: int = 100) -> list[RawListing]:
    """Fetch products from a Best Buy category, sorted price ascending."""
    listings: list[RawListing] = []
    page = 1

    async with make_client(_BASE) as client:
        while True:
            await polite_delay(0.3, 1.0)
            resp = await client.get(
                "/products",
                params={
                    "format": "json",
                    "apiKey": settings.bestbuy_api_key,
                    "categoryPath.id": category_id,
                    "show": _FIELDS,
                    "sort": "salePrice.asc",
                    "pageSize": page_size,
                    "page": page,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            products = data.get("products", [])
            if not products:
                break
            for p in products:
                listing = _parse_product(p)
                if listing:
                    listings.append(listing)
            if page >= data.get("totalPages", 1):
                break
            page += 1
            if len(listings) >= 200:  # cap per category
                break

    return listings


@with_retries
async def lookup_sku(sku: str) -> Optional[RawListing]:
    """Look up a single Best Buy product by SKU."""
    async with make_client(_BASE) as client:
        resp = await client.get(
            f"/products/{sku}.json",
            params={"apiKey": settings.bestbuy_api_key, "show": _FIELDS},
        )
        resp.raise_for_status()
    return _parse_product(resp.json())


async def run_full_scan() -> list[RawListing]:
    """Scan all watched Best Buy categories. Called by scheduler."""
    all_listings: list[RawListing] = []
    for name, cat_id in WATCH_CATEGORIES.items():
        listings = await search_category(cat_id)
        all_listings.extend(listings)
    return all_listings
