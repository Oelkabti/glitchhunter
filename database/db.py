"""
Async PostgreSQL connection pool and data-access helpers.
Uses asyncpg for high-throughput concurrent scanning.
"""
from __future__ import annotations

import asyncpg
from typing import Optional
from config import settings

_pool: Optional[asyncpg.Pool] = None


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=2,
            max_size=10,
            command_timeout=30,
        )
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool:
        await _pool.close()
        _pool = None


# ─── Products ─────────────────────────────────────────────────────────────────

async def upsert_product(
    canonical_name: str,
    brand: str = None,
    model_number: str = None,
    upc: str = None,
    category: str = None,
    msrp: float = None,
) -> str:
    """Insert or update a canonical product. Returns the product UUID."""
    pool = await get_pool()

    # Try to match by model number or UPC first
    existing = None
    async with pool.acquire() as conn:
        if model_number:
            existing = await conn.fetchrow(
                "SELECT id FROM products WHERE model_number = $1 LIMIT 1",
                model_number,
            )
        if not existing and upc:
            existing = await conn.fetchrow(
                "SELECT id FROM products WHERE upc = $1 LIMIT 1", upc
            )

        if existing:
            await conn.execute(
                """UPDATE products SET canonical_name=$1, brand=$2, msrp=$3, updated_at=NOW()
                   WHERE id=$4""",
                canonical_name, brand, msrp, existing["id"],
            )
            return str(existing["id"])

        row = await conn.fetchrow(
            """INSERT INTO products (canonical_name, brand, model_number, upc, category, msrp)
               VALUES ($1,$2,$3,$4,$5,$6) RETURNING id""",
            canonical_name, brand, model_number, upc, category, msrp,
        )
        return str(row["id"])


# ─── Offers ───────────────────────────────────────────────────────────────────

async def insert_offer(
    product_id: str,
    retailer: str,
    price: float,
    external_id: str = None,
    seller: str = None,
    condition: str = "new",
    in_stock: bool = True,
    url: str = None,
    raw_title: str = None,
) -> str:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO offers
               (product_id, retailer, external_id, seller, condition, price, in_stock, url, raw_title)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) RETURNING id""",
            product_id, retailer, external_id, seller, condition,
            price, in_stock, url, raw_title,
        )
        # Also write to price history
        await conn.execute(
            """INSERT INTO price_history (product_id, retailer, price, condition)
               VALUES ($1,$2,$3,$4)""",
            product_id, retailer, price, condition,
        )
        return str(row["id"])


# ─── Price history ────────────────────────────────────────────────────────────

async def get_price_history(product_id: str, retailer: str, days: int = 30) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT price, recorded_at FROM price_history
               WHERE product_id=$1 AND retailer=$2
                 AND recorded_at > NOW() - INTERVAL '1 day' * $3
               ORDER BY recorded_at DESC""",
            product_id, retailer, days,
        )
    return [dict(r) for r in rows]


async def get_all_retailer_prices(product_id: str) -> dict[str, float]:
    """Latest price per retailer for a given product."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT DISTINCT ON (retailer) retailer, price
               FROM price_history
               WHERE product_id = $1
               ORDER BY retailer, recorded_at DESC""",
            product_id,
        )
    return {r["retailer"]: float(r["price"]) for r in rows}


# ─── Alerts ───────────────────────────────────────────────────────────────────

async def create_alert(
    offer_id: str,
    product_id: str,
    glitch_price: float,
    normal_price: float,
    drop_pct: float,
    anomaly_score: float,
) -> str:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO alerts
               (offer_id, product_id, glitch_price, normal_price, drop_pct, anomaly_score)
               VALUES ($1,$2,$3,$4,$5,$6) RETURNING id""",
            offer_id, product_id, glitch_price, normal_price, drop_pct, anomaly_score,
        )
        return str(row["id"])


async def get_live_alerts() -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT a.*, p.canonical_name, p.brand, p.model_number, o.retailer, o.url
               FROM alerts a
               JOIN products p ON p.id = a.product_id
               JOIN offers   o ON o.id = a.offer_id
               WHERE a.status = 'live'
               ORDER BY a.anomaly_score DESC""",
        )
    return [dict(r) for r in rows]


async def expire_alert(alert_id: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE alerts SET status='expired', resolved_at=NOW() WHERE id=$1",
            alert_id,
        )


async def mark_alert_notified(alert_id: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE alerts SET notified_at=NOW() WHERE id=$1", alert_id
        )
