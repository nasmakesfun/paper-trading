# Paper Trading

Paper trading MVP for meme coins (spot DEX Solana) and crypto futures
(perpetual). Paper only: no real money, no exchange keys, no paid APIs.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app/app.py --server.port 8501 --server.address 0.0.0.0
```

Open http://localhost:8501.

## Run on InstaBox

Same commands on the `dev` machine, port 8501. The machine is not
always-on: it auto-pauses after 30 minutes idle and each run lasts at
most 120 minutes. Access is via the `paper.nasspace.my.id` tunnel when
it is up.

## Smoke tests

```bash
python3 tests/test_smoke.py
```

## What is stub

- DexScreener cannot be reached from InstaBox (DNS fails). Meme coin
  data goes through a Cloudflare Worker proxy instead; see
  `proxy-worker.js`. Until the proxy is deployed, meme quotes may show
  as unavailable and the dashboard never fakes a price.
- Binance public API and CoinGecko are used directly, no keys needed.

## Warning

This is a simulation for strategy testing. Results here do not predict
live results. Never trade with real money based on paper results alone.
