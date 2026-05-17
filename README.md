# ⚡ GlitchHunter — Price Error Detection System

Monitors Walmart, Best Buy, and eBay for accidental pricing errors and
sends instant Telegram alerts when a glitch is detected.

---

## Architecture

```
scheduler.py          ← APScheduler daemon (runs every 30 min)
    └─ main.py        ← Orchestrator / pipeline
        ├─ scrapers/
        │   ├─ walmart.py   ← Walmart Open API
        │   ├─ bestbuy.py   ← Best Buy Developer API
        │   └─ ebay.py      ← eBay Browse API
        ├─ detection/
        │   ├─ normalizer.py ← Fuzzy product matching (RapidFuzz)
        │   └─ anomaly.py    ← Multi-signal confidence scoring
        ├─ database/
        │   ├─ schema.sql    ← PostgreSQL schema
        │   └─ db.py         ← asyncpg helpers
        └─ alerts/
            └─ telegram_bot.py ← Rich Telegram notifications
```

---

## Quick Start

### 1. Install dependencies

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Set up PostgreSQL

```bash
psql -U postgres -c "CREATE DATABASE glitchhunter;"
psql -U postgres -d glitchhunter -f database/schema.sql
```

### 3. Configure environment

```bash
cp .env.example .env
# Edit .env with your API keys
```

You need:
- **Walmart API**: Register at [developer.walmart.com](https://developer.walmart.com)
- **Best Buy API**: Register at [developer.bestbuy.com](https://developer.bestbuy.com)
- **eBay API**: Register at [developer.ebay.com](https://developer.ebay.com)
- **Telegram Bot**: Message `@BotFather` → `/newbot` → copy the token

### 4. Run

**One-time scan:**
```bash
python main.py
```

**Continuous daemon (recommended):**
```bash
python scheduler.py
```

---

## Detection Algorithm

Each listing is scored 0–100 across four signals:

| Signal | Max Points | Description |
|---|---|---|
| Historical Drop | 40 | % below 30-day price average |
| Cross-Site Gap | 30 | Gap vs same product on other retailers |
| MSRP Ratio | 20 | Distance from manufacturer list price |
| Availability | 10 | In-stock + sold by retailer directly |

A listing triggers an alert when:
- Score ≥ `MIN_ALERT_SCORE` (default: 80)
- Drop ≥ `MIN_DROP_THRESHOLD` (default: 70%)
- Condition = "new" (used/refurb excluded)

---

## Telegram Alert Example

```
⚡ GLITCH DETECTED — Score 97/100
────────────────────────────────
📦 Sony WH-1000XM5 Headphones
🏷  Sony · WH-1000XM5
📍 Walmart · New · In Stock ✅

💥 Glitch Price:  $2.47
✅ Normal Price:  $279.99
📉 Drop:          99.1%
💰 You save:      $277.52

🔍 price is 99% below 30-day avg; competitors normal
⚠️  Cancel Risk: 🔴 VERY HIGH — order may be cancelled

👉 Buy Now
```

---

## Tuning

Edit `.env` to adjust sensitivity:

```env
MIN_DROP_THRESHOLD=70      # Lower = more alerts (more false positives)
MIN_ALERT_SCORE=80         # Lower = more alerts
SCAN_INTERVAL_MINUTES=30   # How often to scan
```

---

## Folder Structure

```
glitchhunter/
├── main.py            # Core pipeline
├── scheduler.py       # APScheduler daemon
├── config.py          # Settings (pydantic-settings)
├── requirements.txt
├── .env.example
├── database/
│   ├── schema.sql     # PostgreSQL DDL
│   └── db.py          # asyncpg helpers
├── scrapers/
│   ├── base.py        # Shared types + HTTP client
│   ├── walmart.py
│   ├── bestbuy.py
│   └── ebay.py
├── detection/
│   ├── normalizer.py  # Fuzzy product matching
│   └── anomaly.py     # Scoring engine
└── alerts/
    └── telegram_bot.py
```

---

## Next Steps

- [ ] Add affiliate links (Amazon Associates / Walmart / Best Buy) for revenue
- [ ] Build web dashboard (the React app in GlitchHunter.jsx)
- [ ] Add Discord webhook support
- [ ] Watchlist: let users track specific products
- [ ] Deploy on a VPS (DigitalOcean $6/mo droplet is enough for MVP)
