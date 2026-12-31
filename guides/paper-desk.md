# Trading desk

Open the desk at `/paper-desk` after building this source tree and starting the API. Every page and every API route, including pause and resume, requires a login. Localhost is not trusted once the server is running.

Set the password in the environment. Do not commit it:

```bash
export PAPER_DESK_PASSWORD='choose-a-long-password'
```

`API_AUTH_KEY` is used only when `PAPER_DESK_PASSWORD` is unset. Password login stays available. Google sign-in uses `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` from the environment. Do not commit those values. Only `jackccy@gmail.com` can sign in with Google. After a successful login, the server sets an HttpOnly session cookie. A request without that session, or without `Authorization: Bearer` and the password, is refused.

Times on the desk are Hong Kong time, labeled HKT. Bot panels show the current step while a cycle runs. Pause freezes the cycle.

The desk keeps three paper accounts: stocks, crypto, and Polymarket. Each starts with a proposed US$10,000 of pretend money. That figure is not confirmed. Hong Kong dollars are the main display currency.

Live trading is hard-disabled. Broker paper-trade paths are unreachable. Paper means the local ledger only. Real accounts are shown separately and are not connected. This build cannot switch to real trading.

Install from the lockfile, not from a PyPI package or release binary:

```bash
python -m pip install --require-hashes -r requirements-lock.txt
python -m pip install --no-deps -e .
cd frontend && npm ci && npm run build
vibe-trading serve --host 127.0.0.1 --port 8899
```
