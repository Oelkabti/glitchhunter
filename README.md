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

## Deploy to Cloudflare

This repository now includes a Cloudflare Worker + Container deployment:

- `cloudflare/worker.ts` handles HTTP requests and cron triggers.
- `cloudflare/container_server.py` runs scans inside a container.
- `wrangler.jsonc` configures the Worker, Durable Object, container image, and `*/30` cron trigger.

### 1. Prerequisites

- Cloudflare account with Workers enabled
- Wrangler authenticated (`wrangler login`) or `CLOUDFLARE_API_TOKEN` configured
- Docker daemon running locally (required for container image build/push)

### 2. Install deployment dependencies

```bash
npm install
```

### 3. Configure Cloudflare secrets

Set all runtime secrets before first deploy:

```bash
echo "$DATABASE_URL" | npx wrangler secret put DATABASE_URL
echo "$WALMART_CLIENT_ID" | npx wrangler secret put WALMART_CLIENT_ID
echo "$WALMART_CLIENT_SECRET" | npx wrangler secret put WALMART_CLIENT_SECRET
echo "$BESTBUY_API_KEY" | npx wrangler secret put BESTBUY_API_KEY
echo "$EBAY_APP_ID" | npx wrangler secret put EBAY_APP_ID
echo "$EBAY_CERT_ID" | npx wrangler secret put EBAY_CERT_ID
echo "$TELEGRAM_BOT_TOKEN" | npx wrangler secret put TELEGRAM_BOT_TOKEN
echo "$TELEGRAM_CHAT_ID" | npx wrangler secret put TELEGRAM_CHAT_ID
```

Optional thresholds:

```bash
echo "70" | npx wrangler secret put MIN_DROP_THRESHOLD
echo "80" | npx wrangler secret put MIN_ALERT_SCORE
```

### 4. Deploy

```bash
npm run cf:check
npm run cf:deploy
```

### 5. Trigger and monitor

```bash
# Health check
curl https://<your-worker>.workers.dev/health

# Manual scan trigger
curl -X POST https://<your-worker>.workers.dev/scan

# Live logs
npm run cf:tail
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
