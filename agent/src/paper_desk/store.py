"""JSON store for the local paper desk. No broker credentials."""

from __future__ import annotations

import json
import threading
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.config.paths import get_runtime_root

_LOCK = threading.Lock()
STARTING_USD = 10_000.0
STARTING_NOTE = "Proposed starting balance: $10,000 of pretend money. Jack has not confirmed this figure."


def store_path() -> Path:
    path = get_runtime_root() / "paper-desk"
    path.mkdir(parents=True, exist_ok=True)
    return path / "desk.json"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def empty_state() -> dict[str, Any]:
    accounts = {}
    for key, market, watch in (
        ("stocks", "stocks", "AAPL"),
        ("crypto", "crypto", "BTC-USDT"),
        ("polymarket", "polymarket", "Polymarket"),
    ):
        accounts[key] = {
            "id": key,
            "label": {"stocks": "Stocks", "crypto": "Crypto", "polymarket": "Polymarket"}[key],
            "mode": "paper",
            "mode_label": "PAPER",
            "market": market,
            "watch": watch,
            "cash_usd": STARTING_USD,
            "starting_usd": STARTING_USD,
            "starting_note": STARTING_NOTE,
            "position_qty": 0.0,
            "position_cost_usd": 0.0,
            "realized_pnl_usd": 0.0,
            "equity_usd": STARTING_USD,
            "hold_equity_usd": STARTING_USD,
            "hold_qty": 0.0,
            "peak_equity_usd": STARTING_USD,
            "max_drawdown_usd": 0.0,
            "day_start_equity_usd": STARTING_USD,
            "curve": [],
            "quote": None,
        }
    return {
        "paused": False,
        "updated_at": _now(),
        "fx": None,
        "accounts": accounts,
        "trades": [],
        "ideas": [],
        "risk_log": [],
        "feed": [],
        "bots": {
            role: {"role": role, "status": "idle", "detail": "Waiting for the next cycle", "updated_at": _now()}
            for role in ("research", "testing", "critic", "risk", "execution")
        },
        "limits": {
            "max_loss_per_trade_usd": 200.0,
            "daily_loss_limit_usd": 500.0,
            "max_loss_per_trade_note": "Proposed: a paper trade may not lose more than HK$ equivalent of US$200.",
            "daily_loss_note": "Proposed: a paper account stops new buys after a US$500 day loss.",
        },
        "real_accounts": {
            "stocks": {"label": "Real stocks", "connected": False, "mode_label": "REAL — not connected"},
            "crypto": {"label": "Real crypto", "connected": False, "mode_label": "REAL — not connected"},
            "polymarket": {"label": "Real Polymarket", "connected": False, "mode_label": "REAL — not connected"},
        },
        "switch_to_real": {
            "available": False,
            "reason": "Switching from paper to real is not implemented. A later change would still require explicit confirmation and risk checks before any real order.",
        },
        "cycle": 0,
    }


def load_state() -> dict[str, Any]:
    path = store_path()
    if not path.exists():
        state = empty_state()
        save_state(state)
        return state
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = empty_state()
        save_state(payload)
    return payload


def save_state(state: dict[str, Any]) -> None:
    path = store_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def mutate(fn) -> dict[str, Any]:
    with _LOCK:
        state = load_state()
        fn(state)
        state["updated_at"] = _now()
        save_state(state)
        return deepcopy(state)
