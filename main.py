"""
GlitchHunter — core scan pipeline.

Orchestrates:
  1. Parallel scraping of Walmart, Best Buy, eBay
  2. Product normalisation (canonical matching)
  3. Anomaly scoring
  4. Alert dispatch (Telegram)
  5. Database persistence

Run once:   python main.py
Run daemon: python scheduler.py
"""
from __future__ import annotations

import asyncio
import time
from rich.console import Console
from rich.table import Table
from rich import print as rprint

from config import settings
from database import (
    get_pool, upsert_product, insert_offer,
    get_price_history, get_all_retailer_prices,
    create_alert, mark_alert_notified,
)
from scrapers import walmart, bestbuy, ebay, RawListing
from detection import (
    score_listing, is_obvious_glitch, AnomalyResult,
    find_canonical_match, register_product, build_canonical_name,
)
from alerts import send_alert, send_scan_summary

console = Console()


# ─── Step 1: Scrape all retailers in parallel ─────────────────────────────────

async def collect_all_listings() -> list[RawListing]:
    console.log("[bold cyan]▶ Scraping retailers…[/]")
    results = await asyncio.gather(
        walmart.run_full_scan(),
        bestbuy.run_full_scan(),
        ebay.run_full_scan(),
        return_exceptions=True,
    )
    all_listings: list[RawListing] = []
    for retailer_name, result in zip(["Walmart", "Best Buy", "eBay"], results):
        if isinstance(result, Exception):
            console.log(f"  [red]✗ {retailer_name} scan failed: {result}[/]")
        else:
            console.log(f"  [green]✓ {retailer_name}: {len(result)} listings[/]")
            all_listings.extend(result)
    return all_listings


# ─── Step 2 & 3: Normalise + persist listings ─────────────────────────────────

async def process_listing(listing: RawListing) -> tuple[str, str]:
    """
    Match or create a canonical product, then record the offer.
    Returns (product_id, offer_id).
    """
    # Find existing canonical product
    product_id = find_canonical_match(listing)

    if not product_id:
        # New product — create canonical entry
        canonical_name = build_canonical_name(listing)
        product_id = await upsert_product(
            canonical_name=canonical_name,
            brand=listing.brand,
            model_number=listing.model_number,
            upc=listing.upc,
            category=listing.category,
            msrp=listing.msrp,
        )
        register_product(
            product_id=product_id,
            canonical_name=canonical_name,
            brand=listing.brand,
            model_number=listing.model_number,
            upc=listing.upc,
            raw_title=listing.raw_title,
        )

    offer_id = await insert_offer(
        product_id=product_id,
        retailer=listing.retailer,
        price=listing.price,
        external_id=listing.external_id,
        seller=listing.seller,
        condition=listing.condition,
        in_stock=listing.in_stock,
        url=listing.url,
        raw_title=listing.raw_title,
    )
    return product_id, offer_id


# ─── Step 4: Detect anomalies ─────────────────────────────────────────────────

async def detect_anomalies(
    listing: RawListing,
    product_id: str,
    offer_id: str,
) -> tuple[bool, AnomalyResult | None]:
    """
    Score a listing. If anomalous, persist alert and send Telegram message.
    Returns (triggered, result).
    """
    # Quick pre-filter: skip if price is clearly in normal range
    if not is_obvious_glitch(listing.price, listing.normal_price):
        return False, None

    # Gather history + cross-site data from DB
    history_rows = await get_price_history(product_id, listing.retailer, days=30)
    price_history = [float(r["price"]) for r in history_rows]

    all_prices = await get_all_retailer_prices(product_id)
    cross_site = {k: v for k, v in all_prices.items() if k != listing.retailer}

    result = score_listing(
        listing=listing,
        price_history=price_history,
        cross_site_prices=cross_site,
        msrp=listing.msrp,
    )

    if not result.is_glitch:
        return False, result

    # ── Persist alert ─────────────────────────────────────────────────────────
    alert_id = await create_alert(
        offer_id=offer_id,
        product_id=product_id,
        glitch_price=result.glitch_price,
        normal_price=result.normal_price,
        drop_pct=result.drop_pct,
        anomaly_score=result.score,
    )

    # ── Send Telegram alert ───────────────────────────────────────────────────
    sent = await send_alert(
        product_name=listing.raw_title,
        retailer=listing.retailer,
        result=result,
        url=listing.url,
        brand=listing.brand,
        model=listing.model_number,
        category=listing.category,
    )
    if sent:
        await mark_alert_notified(alert_id)

    return True, result


# ─── Main pipeline ────────────────────────────────────────────────────────────

async def run_scan() -> dict:
    start = time.perf_counter()
    console.rule("[bold orange1]GlitchHunter Scan[/]")

    # 1. Scrape
    listings = await collect_all_listings()
    console.log(f"[bold]Total listings collected:[/] {len(listings)}")

    # 2. Process + detect
    glitches: list[tuple[RawListing, AnomalyResult]] = []
    skipped = 0

    # Process in small concurrent batches to avoid overwhelming the DB
    semaphore = asyncio.Semaphore(10)

    async def handle(listing: RawListing):
        nonlocal skipped
        async with semaphore:
            try:
                product_id, offer_id = await process_listing(listing)
                triggered, result = await detect_anomalies(listing, product_id, offer_id)
                if triggered and result:
                    glitches.append((listing, result))
            except Exception as e:
                skipped += 1
                console.log(f"  [dim red]⚠ Skipped {listing.raw_title[:40]}: {e}[/]")

    await asyncio.gather(*[handle(l) for l in listings])

    # 3. Summary
    elapsed = time.perf_counter() - start
    console.log(f"\n[bold green]Scan complete in {elapsed:.1f}s[/]")
    console.log(f"  Listings processed : {len(listings) - skipped}")
    console.log(f"  Glitches detected  : [bold red]{len(glitches)}[/]")

    # Rich table for terminal output
    if glitches:
        table = Table(title="⚡ Detected Glitches", show_lines=True)
        table.add_column("Product", style="white", max_width=40)
        table.add_column("Retailer", style="cyan")
        table.add_column("Glitch $", style="red bold")
        table.add_column("Normal $", style="dim")
        table.add_column("Drop %", style="red")
        table.add_column("Score", style="yellow")

        for listing, result in sorted(glitches, key=lambda x: x[1].score, reverse=True):
            table.add_row(
                listing.raw_title[:40],
                listing.retailer.title(),
                f"${result.glitch_price:.2f}",
                f"${result.normal_price:.2f}",
                f"{result.drop_pct:.1f}%",
                f"{result.score:.0f}/100",
            )
        console.print(table)

    # 4. Scan summary to Telegram
    await send_scan_summary(
        total_scanned=len(listings),
        glitches_found=len(glitches),
        retailers=["walmart", "bestbuy", "ebay"],
        elapsed_secs=elapsed,
    )

    return {
        "total_scanned": len(listings),
        "glitches_found": len(glitches),
        "elapsed": elapsed,
    }


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    asyncio.run(run_scan())
