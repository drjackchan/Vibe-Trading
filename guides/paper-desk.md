# Trading desk

Open the desk at `/paper-desk` after building this source tree and starting the API. Every page and every API route, including pause and resume, requires a login. Localhost is not trusted once the server is running.

Google sign-in is the only way in. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in the environment. Do not commit those values. Only the verified Google account `jackccy@gmail.com` can sign in. After a successful login, the server sets an HttpOnly session cookie. That session can load conversations and use the chat. A request without the session is refused.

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
