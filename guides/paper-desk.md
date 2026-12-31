# Paper trading desk

Open the local desk at `http://127.0.0.1:8899/paper-desk` after building this source tree and starting the API on localhost.

The desk keeps three paper accounts: stocks, crypto, and Polymarket. Each starts with a proposed US$10,000 of pretend money. That figure is not confirmed. Hong Kong dollars are the main display currency.

Live trading is hard-disabled. Broker paper-trade paths are unreachable. Paper means the local ledger only. Real accounts are shown separately and are not connected. This build cannot switch to real trading.

Install from the lockfile, not from a PyPI package or release binary:

```bash
python -m pip install --require-hashes -r requirements-lock.txt
python -m pip install --no-deps -e .
cd frontend && npm ci && npm run build
vibe-trading serve --host 127.0.0.1 --port 8899
```
