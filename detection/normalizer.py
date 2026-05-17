"""
Product normalisation layer.

Problem: The same product appears differently across retailers:
  - "Sony WH-1000XM5"         (Walmart)
  - "Sony WH1000XM5/B Black"  (Best Buy)
  - "WH-1000XM5 Headphones"   (eBay)

Goal: Map all three to ONE canonical product so we can compare prices.

Strategy (in priority order):
  1. Exact UPC / GTIN match
  2. Exact model number match (after normalisation)
  3. Fuzzy title match (brand + model tokens) using RapidFuzz
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from rapidfuzz import fuzz, process

from scrapers.base import RawListing


# ─── Model number normalisation ───────────────────────────────────────────────

_STRIP_PATTERNS = re.compile(r"[\s\-_/\\]")
_COLOR_SUFFIXES = re.compile(
    r"\b(black|white|silver|gold|blue|red|green|platinum|midnight|starlight|graphite|b|w|s|g)\b",
    re.IGNORECASE,
)


def normalise_model(raw: str) -> str:
    """Strip whitespace, dashes, colour suffixes → uppercase."""
    m = raw.upper()
    m = _STRIP_PATTERNS.sub("", m)
    m = _COLOR_SUFFIXES.sub("", m)
    return m.strip()


def normalise_title(raw: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    t = raw.lower()
    t = re.sub(r"[^a-z0-9 ]", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


# ─── Token extraction ─────────────────────────────────────────────────────────

# Common stop words that pollute matching
_STOP = {
    "new", "the", "with", "and", "for", "inch", "in", "pack", "pack",
    "bundle", "set", "kit", "series", "edition", "model", "version",
    "gen", "generation", "pro", "plus", "max", "ultra", "lite",
}


def extract_key_tokens(title: str, brand: str = "", model: str = "") -> str:
    """
    Build a normalised 'fingerprint' string for fuzzy matching.
    Prioritises model number tokens, then brand, then title.
    """
    parts = []
    if model:
        parts.append(normalise_model(model))
    if brand:
        parts.append(brand.upper())
    tokens = normalise_title(title).split()
    filtered = [t for t in tokens if t not in _STOP and len(t) > 1]
    parts.extend(filtered[:8])  # first 8 meaningful title tokens
    return " ".join(parts)


# ─── In-memory canonical product registry ────────────────────────────────────
# Stored as list of (product_id, fingerprint, upc, model_normalised)
# In production this is backed by the products DB table; here we keep a
# hot cache to avoid a DB lookup on every listing.

@dataclass
class CanonicalEntry:
    product_id: str
    canonical_name: str
    fingerprint: str
    upc: str
    model_normalised: str


_registry: list[CanonicalEntry] = []


def register_product(
    product_id: str,
    canonical_name: str,
    brand: str,
    model_number: str,
    upc: str,
    raw_title: str = "",
) -> None:
    """Add or refresh a canonical product in the in-memory registry."""
    entry = CanonicalEntry(
        product_id=product_id,
        canonical_name=canonical_name,
        fingerprint=extract_key_tokens(raw_title or canonical_name, brand, model_number),
        upc=upc or "",
        model_normalised=normalise_model(model_number) if model_number else "",
    )
    # Replace if already registered
    for i, e in enumerate(_registry):
        if e.product_id == product_id:
            _registry[i] = entry
            return
    _registry.append(entry)


# ─── Matching ─────────────────────────────────────────────────────────────────

FUZZY_THRESHOLD = 82   # 0-100; tune this if you get too many false matches


def find_canonical_match(listing: RawListing) -> Optional[str]:
    """
    Return the product_id of the best matching canonical product, or None
    if no confident match is found.
    """
    if not _registry:
        return None

    # 1. UPC exact match (most reliable)
    if listing.upc:
        for entry in _registry:
            if entry.upc and entry.upc == listing.upc:
                return entry.product_id

    # 2. Normalised model number match
    if listing.model_number:
        norm = normalise_model(listing.model_number)
        if norm:
            for entry in _registry:
                if entry.model_normalised and entry.model_normalised == norm:
                    return entry.product_id

    # 3. Fuzzy title match
    fingerprint = extract_key_tokens(listing.raw_title, listing.brand, listing.model_number)
    if not fingerprint or not _registry:
        return None

    candidates = [(e.product_id, e.fingerprint) for e in _registry]
    result = process.extractOne(
        fingerprint,
        [c[1] for c in candidates],
        scorer=fuzz.token_sort_ratio,
        score_cutoff=FUZZY_THRESHOLD,
    )
    if result:
        matched_fp = result[0]
        idx = next(i for i, c in enumerate(candidates) if c[1] == matched_fp)
        return candidates[idx][0]

    return None


def build_canonical_name(listing: RawListing) -> str:
    """Derive a clean canonical name from a listing when no match exists."""
    parts = []
    if listing.brand:
        parts.append(listing.brand.title())
    if listing.model_number:
        parts.append(listing.model_number.upper())

    # Use first ~6 meaningful title words as fallback
    tokens = [
        t for t in normalise_title(listing.raw_title).split()
        if t not in _STOP and len(t) > 1
    ]
    if not parts:
        parts = [t.title() for t in tokens[:6]]

    return " ".join(parts) or listing.raw_title[:80]
