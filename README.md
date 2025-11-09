# Bet Pricing Bot

Watches the bet ticker and posts **one** screenshot per **unique pricing** (event + selection + odds) to Slack. Duplicates suppressed via SQLite.

## Env Vars
- `SLACK_BOT_TOKEN`  (required) — Slack bot token (xoxb-…)
- `SLACK_CHANNEL`    — channel ID (e.g., C02MLC4CRLL) or #channel name
- `TICKER_URL`       — e.g., https://ubo-prod.kingmakers.tech/trading/betticker/ticker/RSK27
- `CHECK_INTERVAL`   — seconds between polls (default 25)
- `FINGERPRINT_TTL_HOURS` — dedupe expiry; 0 = never

## Local run
```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
export SLACK_BOT_TOKEN="xoxb-..."
export SLACK_CHANNEL="C02MLC4CRLL"
export TICKER_URL="https://ubo-prod.kingmakers.tech/trading/betticker/ticker/RSK27"
python app.py
