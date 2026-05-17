"""
Anomaly detection engine.

Combines four weighted signals into a 0-100 confidence score:

  Signal                    Max Points  What it measures
  ─────────────────────────────────────────────────────────
  Historical drop              40       How far current price is below 30-day avg
  Cross-site gap               30       Gap vs same product on other retailers
  MSRP ratio                   20       How far below manufacturer's suggested price
  Availability (stock/seller)  10       Retailer-direct + in-stock = stronger signal

Scores ≥ settings.MIN_ALERT_SCORE trigger a Telegram alert.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Optional

from config import settings
from scrapers.base import RawListing


# ─── Result dataclass ─────────────────────────────────────────────────────────

@dataclass
class AnomalyResult:
    is_glitch: bool
    score: float                   # 0-100
    glitch_price: float
    normal_price: float            # estimated "true" price
    drop_pct: float                # % below normal
    historical_drop_score: float
    cross_site_score: float
    msrp_score: float
    availability_score: float
    reasoning: str


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _calc_historical_drop(current_price: float, history: list[float], max_pts: float = 40.0) -> float:
    """Score based on how far current price is below recent history."""
    if not history or len(history) < 2:
        return 0.0
    avg = statistics.mean(history)
    if avg <= 0:
        return 0.0
    drop_pct = (avg - current_price) / avg * 100
    # 0 pts at 0% drop → 40 pts at 90%+ drop
    return min(drop_pct / 90 * max_pts, max_pts)


def _calc_cross_site_score(
    glitch_price: float,
    other_prices: list[float],
    max_pts: float = 30.0,
) -> float:
    """Score based on gap between glitch price and other retailers."""
    valid = [p for p in other_prices if p > glitch_price * 2]
    if not valid:
        return 0.0
    min_other = min(valid)
    ratio = min_other / glitch_price  # e.g. 100x difference
    # 1x = 0 pts; 10x = 15 pts; 100x+ = 30 pts (log scale feels natural)
    import math
    return min(math.log10(max(ratio, 1)) / 2 * max_pts, max_pts)


def _calc_msrp_score(price: float, msrp: Optional[float], max_pts: float = 20.0) -> float:
    """Score based on distance from MSRP."""
    if not msrp or msrp <= price:
        return 0.0
    drop_pct = (msrp - price) / msrp * 100
    return min(drop_pct / 99 * max_pts, max_pts)


def _calc_availability_score(listing: RawListing, max_pts: float = 10.0) -> float:
    """Retailer-direct + in-stock is a stronger signal."""
    score = 0.0
    if listing.in_stock:
        score += 6.0
    # Sold directly by retailer (not marketplace) → stronger evidence it's a real listing
    seller_lower = (listing.seller or "").lower()
    if listing.retailer in seller_lower or seller_lower in ("walmart", "best buy", "bestbuy", "ebay"):
        score += 4.0
    return min(score, max_pts)


# ─── Main scoring function ────────────────────────────────────────────────────

def score_listing(
    listing: RawListing,
    price_history: list[float],         # recent prices for this product on this retailer
    cross_site_prices: dict[str, float], # {retailer: current_price} excluding this one
    msrp: Optional[float] = None,
) -> AnomalyResult:
    """
    Compute anomaly score for a single listing.

    Args:
        listing:           The listing to evaluate.
        price_history:     List of recent prices (same retailer, same product).
        cross_site_prices: Current prices on other retailers.
        msrp:              Manufacturer's suggested retail price if known.

    Returns:
        AnomalyResult with full breakdown.
    """
    price = listing.price
    other_prices = list(cross_site_prices.values())

    # ── Signal scores ─────────────────────────────────────────────────────────
    h_score   = _calc_historical_drop(price, price_history)
    cs_score  = _calc_cross_site_score(price, other_prices)
    m_score   = _calc_msrp_score(price, msrp or listing.msrp)
    av_score  = _calc_availability_score(listing)
    total     = round(h_score + cs_score + m_score + av_score, 2)

    # ── Estimate "true" normal price ──────────────────────────────────────────
    normal_candidates = [p for p in other_prices if p > price * 2]
    if price_history:
        normal_candidates.append(statistics.mean(price_history))
    if msrp and msrp > price * 2:
        normal_candidates.append(msrp)
    normal_price = statistics.mean(normal_candidates) if normal_candidates else price

    drop_pct = (normal_price - price) / normal_price * 100 if normal_price > price else 0.0

    # ── Reasoning string ──────────────────────────────────────────────────────
    reasons = []
    if h_score > 20:
        reasons.append(f"price is {drop_pct:.0f}% below 30-day avg of ${normal_price:.2f}")
    if cs_score > 15:
        other_str = ", ".join(f"{r}=${p:.2f}" for r, p in cross_site_prices.items())
        reasons.append(f"competitors still show normal pricing ({other_str})")
    if m_score > 10:
        reasons.append(f"MSRP is ${(msrp or listing.msrp or 0):.2f}")
    if av_score >= 6:
        reasons.append("in-stock and sold by retailer directly")
    reasoning = "; ".join(reasons) if reasons else "marginal signals"

    is_glitch = (
        total >= settings.min_alert_score
        and drop_pct >= settings.min_drop_threshold
        and listing.condition == "new"  # skip refurb/used
    )

    return AnomalyResult(
        is_glitch=is_glitch,
        score=total,
        glitch_price=price,
        normal_price=round(normal_price, 2),
        drop_pct=round(drop_pct, 2),
        historical_drop_score=round(h_score, 2),
        cross_site_score=round(cs_score, 2),
        msrp_score=round(m_score, 2),
        availability_score=round(av_score, 2),
        reasoning=reasoning,
    )


def is_obvious_glitch(price: float, normal_price: float) -> bool:
    """Quick pre-filter before full scoring — skip obviously normal prices."""
    if normal_price <= 0:
        return False
    return (normal_price - price) / normal_price * 100 >= settings.min_drop_threshold
