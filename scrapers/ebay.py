"""
eBay scraper using the eBay Browse API (v1).
Docs: https://developer.ebay.com/api-docs/buy/browse/overview.html

Setup:
  1. Register at developer.ebay.com → create a keyset
  2. Use Client Credentials flow to get an Application token
  3. Add EBAY_APP_ID + EBAY_CERT_ID to .env
"""
from __future__ import annotations

import base64
import time
from typing import Optional

from config import settings
from .base import RawListing, make_client, with_retries, polite_delay

_AUTH_URL  = "https://api.ebay.com/identity/v1/oauth2/token"
_BASE      = "https://api.ebay.com/buy/browse/v1"

# eBay category IDs
WATCH_CATEGORIES = {
    "Headphones":       "112529",
    "TVs":              "11071",
    "Laptops":          "177",
    "Cell Phones":      "9355",
    "Cameras":          "31388",
    "Gaming Consoles":  "139971",
    "Smart Speakers":   "3749",
    "Large Appliances": "20710",
}

_token_cache: dict = {}


async def _get_app_token() -> str:
    now = time.time()
    if _token_cache.get("expires_at", 0) > now + 60:
        return _token_cache["token"]

    credentials = base64.b64encode(
        f"{settings.ebay_app_id}:{settings.ebay_cert_id}".encode()
    ).decode()

    async with make_client() as client:
        resp = await client.post(
            _AUTH_URL,
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "grant_type": "client_credentials",
                "scope": "https://api.ebay.com/oauth/api_scope",
            },
        )
        resp.raise_for_status()
        data = resp.json()

    _token_cache["token"] = data["access_token"]
    _token_cache["expires_at"] = now + int(data.get("expires_in", 7200))
    return _token_cache["token"]


def _parse_item(item: dict) -> Optional[RawListing]:
    try:
        price_info = item.get("price", {})
        price = float(price_info.get("value", 0))
        if price <= 0:
            return None

        # Shipping included in some listings
        ship = item.get("shippingOptions", [])
        ship_cost = 0.0
        if ship:
            ship_cost_raw = ship[0].get("shippingCost", {}).get("value", "0")
            ship_cost = float(ship_cost_raw)
        total_price = price + ship_cost

        # eBay doesn't always provide MSRP; use marketplacePrice if available
        mrp_raw = item.get("marketplacePrice", {}).get("value")
        normal_price = float(mrp_raw) if mrp_raw else total_price

        condition = item.get("condition", "NEW").lower()
        if "new" in condition:
            condition = "new"
        elif "refurb" in condition or "renew" in condition:
            condition = "refurbished"
        else:
            condition = "used"

        seller_info = item.get("seller", {})
        seller = seller_info.get("username", "")

        categories = item.get("categories", [])
        category = categories[0].get("categoryName", "") if categories else ""

        # Build item URL
        item_url = item.get("itemWebUrl", f"https://ebay.com/itm/{item.get('itemId','')}")

        # Try to extract brand/model from additional attributes
        brand = ""
        model = ""
        upc = ""
        for attr in item.get("additionalImages", []):  # placeholder; real path below
            pass
        for attr in item.get("localizedAspects", []):
            n, v = attr.get("name", ""), attr.get("value", "")
            if n.lower() == "brand":
                brand = v
            elif n.lower() in ("mpn", "model", "model number"):
                model = v
            elif n.lower() in ("upc", "ean", "gtin"):
                upc = v

        in_stock = item.get("buyingOptions", []) != [] and "FIXED_PRICE" in item.get("buyingOptions", [])

        return RawListing(
            retailer="ebay",
            external_id=item.get("itemId", ""),
            raw_title=item.get("title", ""),
            price=total_price,
            normal_price=normal_price,
            in_stock=in_stock,
            url=item_url,
            brand=brand,
            model_number=model,
            upc=upc,
            category=category,
            condition=condition,
            seller=seller,
            image_url=item.get("image", {}).get("imageUrl", ""),
        )
    except (KeyError, TypeError, ValueError):
        return None


@with_retries
async def search_category(category_id: str, limit: int = 100) -> list[RawListing]:
    token = await _get_app_token()
    listings: list[RawListing] = []
    offset = 0
    page_size = 50

    async with make_client(_BASE, {"Authorization": f"Bearer {token}"}) as client:
        while len(listings) < limit:
            await polite_delay(0.5, 1.5)
            resp = await client.get(
                "/item_summary/search",
                params={
                    "category_ids": category_id,
                    "filter": "buyingOptions:{FIXED_PRICE},conditions:{NEW}",
                    "sort": "price",               # lowest first
                    "limit": page_size,
                    "offset": offset,
                    "fieldgroups": "EXTENDED",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            items = data.get("itemSummaries", [])
            if not items:
                break
            for item in items:
                listing = _parse_item(item)
                if listing:
                    listings.append(listing)
            offset += len(items)
            if offset >= data.get("total", 0):
                break

    return listings


async def run_full_scan() -> list[RawListing]:
    all_listings: list[RawListing] = []
    for name, cat_id in WATCH_CATEGORIES.items():
        listings = await search_category(cat_id)
        all_listings.extend(listings)
    return all_listings
