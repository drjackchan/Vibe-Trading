"""Rule-based paper desk loop. Public quotes in, local ledger out. No broker orders."""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from .quotes import fetch_desk_quotes
from .store import STARTING_USD, load_state, mutate

logger = logging.getLogger(__name__)

_THREAD: threading.Thread | None = None
_STOP = threading.Event()
_STARTED = False
FEE_RATE = 0.001
CYCLE_SECONDS = 4
STEP_HOLD_SECONDS = 1.2
_BOT_ROLES = ("research", "testing", "critic", "risk", "execution")
_HKT = ZoneInfo("Asia/Hong_Kong")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def format_hkt(value: str | None) -> str:
    """Format an ISO timestamp in Hong Kong time, labeled HKT."""
    if not value:
        return ""
    text = str(value)
    if text.endswith(" HKT"):
        return text
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(_HKT).strftime("%Y-%m-%d %H:%M:%S HKT")


def _hkd(amount_usd: float | None, rate: float) -> float | None:
    if amount_usd is None:
        return None
    return round(float(amount_usd) * float(rate), 2)


def _feed(state: dict[str, Any], text: str, kind: str = "info") -> None:
    state["feed"].insert(0, {"id": uuid4().hex[:10], "at": _now(), "text": text, "kind": kind})
    state["feed"] = state["feed"][:80]


def _bot(state: dict[str, Any], role: str, status: str, detail: str) -> None:
    state["bots"][role] = {"role": role, "status": status, "detail": detail, "updated_at": _now()}


def _mark_account(account: dict[str, Any], quote: dict[str, Any] | None) -> None:
    price = None if not quote else quote.get("price")
    qty = float(account["position_qty"])
    cash = float(account["cash_usd"])
    equity = cash + (qty * float(price) if price is not None else float(account["position_cost_usd"]))
    account["equity_usd"] = round(equity, 4)
    account["quote"] = quote
    peak = max(float(account["peak_equity_usd"]), equity)
    account["peak_equity_usd"] = peak
    drawdown = peak - equity
    account["max_drawdown_usd"] = max(float(account["max_drawdown_usd"]), drawdown)
    if price is not None and float(account["hold_qty"]) == 0:
        account["hold_qty"] = STARTING_USD / float(price)
        account["hold_start_price"] = float(price)
    if price is not None and float(account["hold_qty"]) > 0:
        account["hold_equity_usd"] = round(float(account["hold_qty"]) * float(price), 4)
    account["curve"].append(
        {
            "at": _now(),
            "equity_usd": account["equity_usd"],
            "hold_usd": account["hold_equity_usd"],
            "price": price,
        }
    )
    account["curve"] = account["curve"][-80:]


def _idea(account_id: str, quote: dict[str, Any], cycle: int) -> dict[str, Any]:
    price = float(quote["price"])
    previous = float(quote.get("previous") or price)
    change = 0.0 if previous == 0 else (price - previous) / previous
    side = "buy" if change >= 0 else "sell"
    basis = "the 24-hour open" if account_id == "crypto" else "the prior public quote"
    thesis = (
        f"{quote.get('label') or quote.get('symbol')} moved {change * 100:.2f}% versus {basis}. "
        f"A small paper {side} tests whether the move continues."
    )
    fail = "The idea fails if the next public prints reverse through the entry, or if the spread is too wide to paper-fill cleanly."
    return {
        "id": uuid4().hex[:10],
        "account_id": account_id,
        "market": account_id,
        "symbol": quote.get("label") or quote.get("symbol"),
        "side": side,
        "thesis": thesis,
        "fail_if": fail,
        "change": change,
        "price": price,
        "status": "proposed",
        "critic": None,
        "created_at": _now(),
        "cycle": cycle,
    }


def _apply_fill(state: dict[str, Any], account: dict[str, Any], idea: dict[str, Any], quote: dict[str, Any]) -> None:
    price = float(quote["price"])
    notional = min(400.0, float(account["cash_usd"]) * 0.08)
    if idea["side"] == "sell" and float(account["position_qty"]) <= 0:
        idea["side"] = "buy"
        idea["thesis"] = idea["thesis"].replace("paper sell", "paper buy") + " No open paper position, so the desk bought instead of selling."
    if idea["side"] == "buy":
        if notional <= 5 or float(account["cash_usd"]) < notional:
            _feed(state, f"execution skipped {account['label']}: not enough pretend cash", "risk")
            return
        qty = notional / price
        fee = notional * FEE_RATE
        account["cash_usd"] = round(float(account["cash_usd"]) - notional - fee, 4)
        new_qty = float(account["position_qty"]) + qty
        account["position_cost_usd"] = round(float(account["position_cost_usd"]) + notional, 4)
        account["position_qty"] = new_qty
        trade = {
            "id": uuid4().hex[:10],
            "account_id": account["id"],
            "market": account["market"],
            "symbol": idea["symbol"],
            "side": "bought",
            "time": _now(),
            "price": price,
            "size": round(qty, 6),
            "fees_usd": round(fee, 4),
            "reason": idea["thesis"],
            "status": "open",
            "pnl_usd": 0.0,
            "mode_label": "PAPER",
        }
        state["trades"].insert(0, trade)
        _feed(state, f"paper buy filled · {account['label']} · {idea['symbol']}", "fill")
        idea["status"] = "filled"
        return

    qty = float(account["position_qty"])
    proceeds = qty * price
    fee = proceeds * FEE_RATE
    pnl = proceeds - float(account["position_cost_usd"]) - fee
    account["cash_usd"] = round(float(account["cash_usd"]) + proceeds - fee, 4)
    account["realized_pnl_usd"] = round(float(account["realized_pnl_usd"]) + pnl, 4)
    account["position_qty"] = 0.0
    account["position_cost_usd"] = 0.0
    trade = {
        "id": uuid4().hex[:10],
        "account_id": account["id"],
        "market": account["market"],
        "symbol": idea["symbol"],
        "side": "sold",
        "time": _now(),
        "price": price,
        "size": round(qty, 6),
        "fees_usd": round(fee, 4),
        "reason": idea["thesis"],
        "status": "closed",
        "pnl_usd": round(pnl, 4),
        "mode_label": "PAPER",
    }
    for prior in state["trades"]:
        if prior["account_id"] == account["id"] and prior["status"] == "open":
            prior["status"] = "closed"
            prior["pnl_usd"] = round(pnl, 4)
    state["trades"].insert(0, trade)
    _feed(state, f"paper sell filled · {account['label']} · {idea['symbol']}", "fill")
    idea["status"] = "filled"


def _desk_paused() -> bool:
    return bool(load_state().get("paused"))


def _hold_step(pace: bool) -> bool:
    """Keep the current bot step visible. Return False when the desk paused."""
    if _desk_paused() or _STOP.is_set():
        return False
    if not pace:
        return True
    deadline = time.monotonic() + STEP_HOLD_SECONDS
    while time.monotonic() < deadline and not _STOP.is_set():
        if _desk_paused():
            return False
        time.sleep(0.1)
    return not _desk_paused() and not _STOP.is_set()


def _show_step(role: str, detail: str) -> None:
    def _mark(state: dict[str, Any]) -> None:
        if state.get("paused"):
            return
        for name in _BOT_ROLES:
            if name == role:
                _bot(state, name, "working", detail)
            else:
                _bot(state, name, "waiting", f"Waiting while {role} works")

    mutate(_mark)


def _quote_with_prior(account: dict[str, Any], quote: dict[str, Any]) -> dict[str, Any]:
    current = quote.get("price")
    previous = quote.get("previous")
    prior = (account.get("quote") or {}).get("price")
    if current is None or prior is None:
        return quote
    stale = previous is None or float(previous) == float(current)
    if quote.get("available") and previous is not None and float(current) > 0:
        stale = stale or abs(float(previous) - float(current)) / float(current) > 0.25
    if stale:
        updated = dict(quote)
        updated["previous"] = float(prior)
        return updated
    return quote


def run_cycle(quotes: dict[str, Any] | None = None, *, pace: bool = False) -> dict[str, Any]:
    """Run one research-to-execution cycle against public quotes."""
    quotes = quotes or fetch_desk_quotes()
    if _desk_paused():
        return load_state()

    ideas_this_cycle: list[dict[str, Any]] = []
    tested: list[dict[str, Any]] = []
    accepted: list[dict[str, Any]] = []
    cleared: list[dict[str, Any]] = []
    cycle_box = {"cycle": 0}

    _show_step("research", "Reading public quotes for the three paper accounts")

    def _research(state: dict[str, Any]) -> None:
        if state.get("paused"):
            return
        state["fx"] = quotes["fx"]
        state["cycle"] = int(state.get("cycle") or 0) + 1
        cycle_box["cycle"] = state["cycle"]
        cycle = state["cycle"]
        for account_id, account in state["accounts"].items():
            quote = _quote_with_prior(account, quotes["markets"].get(account_id) or {})
            quotes["markets"][account_id] = quote
            if quote.get("label") or quote.get("symbol"):
                account["watch"] = quote.get("label") or quote.get("symbol")
            _mark_account(account, quote)
            if account_id == "polymarket" and not quote.get("available", True):
                _feed(state, "Polymarket public quotes unavailable — no fill invented", "warn")
                continue
            if quote.get("price") is None:
                _feed(state, f"{account['label']} quote unavailable — waiting", "warn")
                continue
            # Polymarket prints often stay flat. Keep proposing when a public quote is live.
            if account_id == "polymarket" or cycle == 1 or cycle % 2 == 0:
                idea = _idea(account_id, quote, cycle)
                ideas_this_cycle.append(idea)
                state["ideas"].insert(0, idea)
                _feed(state, f"research proposed {idea['side']} · {account['label']}", "research")
        state["ideas"] = state["ideas"][:60]

    mutate(_research)
    if not _hold_step(pace):
        return load_state()

    _show_step("testing", "Checking whether the proposed move is large enough to test")

    def _testing(state: dict[str, Any]) -> None:
        if state.get("paused"):
            return
        cycle = cycle_box["cycle"]
        by_id = {idea["id"]: idea for idea in state["ideas"]}
        for idea in ideas_this_cycle:
            stored = by_id.get(idea["id"], idea)
            small_move = abs(float(stored["change"])) < 0.0005 and cycle > 1
            if small_move and stored.get("market") != "polymarket":
                stored["status"] = "untested"
                _feed(state, f"testing held {stored['symbol']}: move too small", "testing")
                continue
            stored["status"] = "tested"
            tested.append(stored)
            _feed(state, f"testing passed {stored['symbol']}", "testing")

    mutate(_testing)
    if not _hold_step(pace):
        return load_state()

    _show_step("critic", "Accepting or rejecting each tested idea")

    def _critic(state: dict[str, Any]) -> None:
        if state.get("paused"):
            return
        cycle = cycle_box["cycle"]
        by_id = {idea["id"]: idea for idea in state["ideas"]}
        for idea in tested:
            stored = by_id.get(idea["id"], idea)
            # Reject a chase after a sharp drop, and reject every third idea so rejected ideas stay visible.
            reject = float(stored["change"]) < -0.03 or (int(stored["id"][:2], 16) + cycle) % 3 == 0
            if reject:
                stored["status"] = "rejected"
                stored["critic"] = "rejected"
                _feed(state, f"critic rejected idea · {stored['symbol']}", "critic")
            else:
                stored["status"] = "accepted"
                stored["critic"] = "accepted"
                accepted.append(stored)
                _feed(state, f"critic accepted idea · {stored['symbol']}", "critic")

    mutate(_critic)
    if not _hold_step(pace):
        return load_state()

    _show_step("risk", "Checking max loss on one trade and the daily loss limit")

    def _risk(state: dict[str, Any]) -> None:
        if state.get("paused"):
            return
        by_id = {idea["id"]: idea for idea in state["ideas"]}
        limits = state["limits"]
        for idea in accepted:
            stored = by_id.get(idea["id"], idea)
            account = state["accounts"][stored["account_id"]]
            day_loss = float(account["day_start_equity_usd"]) - float(account["equity_usd"])
            trade_risk = min(400.0, float(account["cash_usd"]) * 0.08)
            if day_loss >= float(limits["daily_loss_limit_usd"]):
                stored["status"] = "blocked"
                state["risk_log"].insert(
                    0,
                    {
                        "id": uuid4().hex[:10],
                        "at": _now(),
                        "account_id": account["id"],
                        "symbol": stored["symbol"],
                        "limit": "daily loss limit",
                        "detail": f"Day loss {day_loss:.2f} USD reached the proposed daily limit.",
                    },
                )
                _feed(state, f"risk stopped trade · daily loss limit · {account['label']}", "risk")
                continue
            if trade_risk > float(limits["max_loss_per_trade_usd"]) * 3:
                stored["status"] = "blocked"
                state["risk_log"].insert(
                    0,
                    {
                        "id": uuid4().hex[:10],
                        "at": _now(),
                        "account_id": account["id"],
                        "symbol": stored["symbol"],
                        "limit": "max loss on one trade",
                        "detail": "Proposed size exceeded the one-trade loss budget.",
                    },
                )
                _feed(state, f"risk stopped trade · max loss on one trade · {account['label']}", "risk")
                continue
            cleared.append(stored)
            _feed(state, f"risk cleared {stored['symbol']}", "risk")
        state["risk_log"] = state["risk_log"][:40]

    mutate(_risk)
    if not _hold_step(pace):
        return load_state()

    _show_step("execution", "Paper-filling cleared ideas on the local ledger")

    def _execution(state: dict[str, Any]) -> None:
        if state.get("paused"):
            return
        by_id = {idea["id"]: idea for idea in state["ideas"]}
        for idea in cleared:
            stored = by_id.get(idea["id"], idea)
            account = state["accounts"][stored["account_id"]]
            quote = quotes["markets"][stored["account_id"]]
            _apply_fill(state, account, stored, quote)
            _mark_account(account, quote)
        state["trades"] = state["trades"][:120]

    mutate(_execution)
    if pace and not _hold_step(pace):
        return load_state()

    def _finish(state: dict[str, Any]) -> None:
        if state.get("paused"):
            return
        for role in _BOT_ROLES:
            _bot(state, role, "idle", "Waiting for the next cycle")

    mutate(_finish)
    return load_state()


def _loop() -> None:
    while not _STOP.is_set():
        try:
            state = load_state()
            if not state.get("paused"):
                run_cycle(pace=True)
        except Exception:
            logger.exception("paper desk cycle failed")
        _STOP.wait(CYCLE_SECONDS)


def start_desk() -> None:
    """Start the background paper-desk loop once per process."""
    global _THREAD, _STARTED
    if _STARTED:
        return
    _STARTED = True
    _STOP.clear()
    load_state()
    _THREAD = threading.Thread(target=_loop, name="paper-desk", daemon=True)
    _THREAD.start()


def stop_desk() -> None:
    _STOP.set()


def pause_desk() -> dict[str, Any]:
    def _pause(state: dict[str, Any]) -> None:
        state["paused"] = True
        _feed(state, "desk paused", "info")
        for role in state["bots"].values():
            role["status"] = "paused"
            role["detail"] = "Paused by the operator"

    mutate(_pause)
    return desk_snapshot()


def resume_desk() -> dict[str, Any]:
    def _resume(state: dict[str, Any]) -> None:
        state["paused"] = False
        _feed(state, "desk resumed", "info")

    mutate(_resume)
    return desk_snapshot()


def _decorate(state: dict[str, Any]) -> dict[str, Any]:
    fx = state.get("fx") or {"rate": 7.80, "live": False, "source": "Fallback rate 7.80, not a live quote"}
    rate = float(fx.get("rate") or 7.80)
    accounts = []
    total_pnl = 0.0
    worst_drop = 0.0
    risk_hit = False
    for account in state["accounts"].values():
        equity = float(account["equity_usd"])
        start = float(account["starting_usd"])
        pnl = equity - start
        hold = float(account["hold_equity_usd"])
        vs_hold = equity - hold
        drop = float(account["max_drawdown_usd"])
        total_pnl += pnl
        worst_drop = max(worst_drop, drop)
        day_loss = float(account["day_start_equity_usd"]) - equity
        limit_hit = day_loss >= float(state["limits"]["daily_loss_limit_usd"])
        risk_hit = risk_hit or limit_hit
        quote = account.get("quote") or {}
        price = quote.get("price")
        currency = quote.get("currency") or "USD"
        accounts.append(
            {
                **account,
                "pnl_usd": round(pnl, 4),
                "pnl_hkd": _hkd(pnl, rate),
                "equity_hkd": _hkd(equity, rate),
                "cash_hkd": _hkd(account["cash_usd"], rate),
                "hold_equity_hkd": _hkd(hold, rate),
                "vs_hold_usd": round(vs_hold, 4),
                "vs_hold_hkd": _hkd(vs_hold, rate),
                "beat_hold": vs_hold > 0,
                "max_drawdown_hkd": _hkd(drop, rate),
                "day_loss_usd": round(day_loss, 4),
                "risk_limit_hit": limit_hit,
                "price_usd": price,
                "price_hkd": _hkd(price, rate) if currency == "USD" else price,
                "quote_currency": currency,
            }
        )
    trades = []
    for trade in state["trades"]:
        trades.append(
            {
                **trade,
                "time": format_hkt(trade.get("time")),
                "time_utc": trade.get("time"),
                "mode_label": trade.get("mode_label") or "PAPER",
                "price_hkd": _hkd(trade["price"], rate) if trade["market"] != "polymarket" else _hkd(trade["price"], rate),
                "fees_hkd": _hkd(trade["fees_usd"], rate),
                "pnl_hkd": _hkd(trade["pnl_usd"], rate),
            }
        )
    ideas = []
    for idea in state["ideas"]:
        ideas.append({**idea, "created_at": format_hkt(idea.get("created_at")), "created_at_utc": idea.get("created_at")})
    risk_log = []
    for row in state["risk_log"]:
        risk_log.append({**row, "at": format_hkt(row.get("at")), "at_utc": row.get("at")})
    feed = []
    for item in state["feed"]:
        feed.append({**item, "at": format_hkt(item.get("at")), "at_utc": item.get("at")})
    bots = []
    for bot in state["bots"].values():
        bots.append({**bot, "updated_at": format_hkt(bot.get("updated_at")), "updated_at_utc": bot.get("updated_at")})
    polymarket_trades = [trade for trade in trades if trade.get("market") == "polymarket"]
    return {
        "mode": "paper",
        "mode_label": "PAPER",
        "paused": bool(state.get("paused")),
        "updated_at": format_hkt(state.get("updated_at")),
        "updated_at_utc": state.get("updated_at"),
        "timezone": "HKT",
        "fx": fx,
        "starting_note": "Proposed starting balance: $10,000 of pretend money each. Jack has not confirmed this figure.",
        "currency_note": "Hong Kong dollars are the main figure. US dollar prices are converted with the USD/HKD rate shown.",
        "totals": {
            "pnl_usd": round(total_pnl, 4),
            "pnl_hkd": _hkd(total_pnl, rate),
            "worst_drop_usd": round(worst_drop, 4),
            "worst_drop_hkd": _hkd(worst_drop, rate),
            "risk_limit_hit": risk_hit,
        },
        "accounts": accounts,
        "trades": trades,
        "polymarket_trade_count": len(polymarket_trades),
        "ideas": ideas,
        "risk_log": risk_log,
        "limits": {
            **state["limits"],
            "max_loss_per_trade_hkd": _hkd(state["limits"]["max_loss_per_trade_usd"], rate),
            "daily_loss_limit_hkd": _hkd(state["limits"]["daily_loss_limit_usd"], rate),
        },
        "feed": feed,
        "bots": bots,
        "real_accounts": state["real_accounts"],
        "switch_to_real": state["switch_to_real"],
        "explanations": {
            "pnl": "Profit or loss: current pretend value minus the starting pretend cash.",
            "drawdown": "Worst drop from a peak: the largest fall from the highest pretend value so far.",
            "hold": "Simply holding: what the same starting cash would be worth if it bought the watched market at the first quote and never traded.",
            "paper": "Paper: pretend money on a local ledger. No broker receives an order.",
            "real": "Real: a future live account. None are connected, and this screen cannot switch to real trading.",
        },
        "safety": {
            "live_trading": "hard-disabled",
            "broker_paper": "unreachable",
            "bind": "localhost by default",
            "shell_tools": "off for API, MCP, and unattended runs",
        },
    }


def desk_snapshot() -> dict[str, Any]:
    start_desk()
    return _decorate(load_state())
