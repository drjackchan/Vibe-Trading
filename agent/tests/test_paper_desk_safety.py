"""Paper-desk fork safety: live and broker-write paths stay unreachable."""

from src.paper_only import (
    live_trading_disabled,
    profile_places_broker_orders,
    refuse_broker_write,
)
from src.trading.profiles import profile_by_id, save_selected_profile_id
from src.trading.service import place_order
from src.paper_desk.engine import _decorate, format_hkt, run_cycle
from src.paper_desk.store import empty_state
from src.orjson_isolate import isolate_orjson


def test_live_trading_is_hard_disabled():
    assert live_trading_disabled() is True


def test_live_and_broker_paper_profiles_are_write_profiles():
    live = profile_by_id("alpaca-live-trade")
    paper = profile_by_id("alpaca-paper-trade")
    readonly = profile_by_id("ibkr-paper-local")
    assert profile_places_broker_orders(live) is True
    assert profile_places_broker_orders(paper) is True
    assert profile_places_broker_orders(readonly) is False


def test_place_order_refuses_live_and_broker_paper():
    live = place_order("AAPL", "alpaca-live-trade", side="buy", quantity=1)
    paper = place_order("AAPL", "alpaca-paper-trade", side="buy", quantity=1)
    assert live["status"] == "error"
    assert paper["status"] == "error"
    assert "hard-disabled" in live["error"] or "unreachable" in live["error"]
    assert "local paper ledger" in paper["error"]


def test_selecting_a_broker_write_profile_fails():
    try:
        save_selected_profile_id("okx-live-trade")
    except ValueError as exc:
        assert "unreachable" in str(exc)
    else:
        raise AssertionError("live profile selection should fail")


def test_refuse_broker_write_allows_readonly():
    assert refuse_broker_write(profile_by_id("ibkr-paper-local")) is None


def test_paper_desk_cycle_uses_supplied_quotes(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBE_TRADING_HOME", str(tmp_path))
    quotes = {
        "fx": {"rate": 7.8, "live": True, "source": "test"},
        "markets": {
            "stocks": {"symbol": "AAPL", "label": "AAPL", "price": 100.0, "previous": 99.0, "currency": "USD", "source": "test", "live": True},
            "crypto": {"symbol": "BTC-USDT", "label": "BTC-USDT", "price": 50000.0, "previous": 49000.0, "currency": "USD", "source": "test", "live": True},
            "polymarket": {"symbol": "Test market", "label": "Test market", "price": 0.42, "previous": 0.42, "currency": "USD", "source": "test", "live": True, "available": True},
        },
    }
    state = run_cycle(quotes)
    for _ in range(5):
        if any(trade["market"] == "polymarket" for trade in state["trades"]):
            break
        state = run_cycle(quotes)
    decorated = _decorate(state)
    assert decorated["mode_label"] == "PAPER"
    assert len(decorated["accounts"]) == 3
    assert decorated["accounts"][0]["equity_hkd"] is not None
    assert decorated["switch_to_real"]["available"] is False
    assert decorated["updated_at"].endswith(" HKT")
    poly = [trade for trade in decorated["trades"] if trade["market"] == "polymarket"]
    assert poly
    assert decorated["polymarket_trade_count"] == len(poly)
    assert all(trade["mode_label"] == "PAPER" for trade in poly)
    assert all(str(trade["time"]).endswith(" HKT") for trade in poly)


def test_polymarket_unavailable_does_not_invent_fill(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBE_TRADING_HOME", str(tmp_path))
    quotes = {
        "fx": {"rate": 7.8, "live": False, "source": "fallback"},
        "markets": {
            "stocks": {"symbol": "AAPL", "label": "AAPL", "price": 100.0, "previous": 100.0, "currency": "USD", "live": True},
            "crypto": {"symbol": "BTC-USDT", "label": "BTC-USDT", "price": 1.0, "previous": 1.0, "currency": "USD", "live": True},
            "polymarket": {"symbol": "Polymarket", "available": False, "price": None, "live": False, "error": "unavailable"},
        },
    }
    state = run_cycle(quotes)
    assert all(trade["market"] != "polymarket" for trade in state["trades"])
    assert any("no fill invented" in item["text"] for item in state["feed"])


def test_orjson_isolation_points_ccxt_at_stdlib_json():
    status = isolate_orjson()
    assert status["status"] == "isolated"
    import importlib
    import json

    exchange = importlib.import_module("ccxt.base.exchange")
    assert exchange.json_parser is json
    assert exchange.Exchange.on_json_response(b'{"ok": true}') == {"ok": True}


def test_format_hkt_labels_hong_kong_time():
    assert format_hkt("2026-12-31T04:00:39.368305+00:00") == "2026-12-31 12:00:39 HKT"


def test_empty_state_labels_proposed_balance():
    state = empty_state()
    assert state["accounts"]["stocks"]["starting_usd"] == 10000
    assert "not confirmed" in state["accounts"]["stocks"]["starting_note"]
