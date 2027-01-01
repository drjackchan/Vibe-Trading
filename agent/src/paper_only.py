"""Paper-only lock for this fork.

Live broker orders, broker paper/sandbox orders, live-runner starts, and
mandate commits that can authorize live orders are unreachable. Paper means
the local simulation ledger only.
"""

from __future__ import annotations

from typing import Any

PAPER_ONLY = True

LIVE_DISABLED_ERROR = (
    "Live trading is hard-disabled on this paper-desk fork. "
    "Paper means the local paper ledger only. No broker order can be sent."
)
BROKER_PAPER_DISABLED_ERROR = (
    "Broker paper-trade and sandbox order paths are unreachable on this fork. "
    "Paper means the local paper ledger only."
)
MANDATE_DISABLED_ERROR = (
    "Mandate commit is hard-disabled because it can authorize live orders."
)
RUNNER_DISABLED_ERROR = "The live runner is hard-disabled on this paper-desk fork."
PROFILE_DISABLED_ERROR = (
    "That connector profile can place broker orders and is unreachable. "
    "Use the local paper ledger."
)


def live_trading_disabled() -> bool:
    """Return whether this process refuses every live or broker-write path."""
    return PAPER_ONLY


def profile_places_broker_orders(profile: Any) -> bool:
    """Return True when a profile can send an order to a broker or sandbox."""
    if profile is None:
        return False
    if bool(getattr(profile, "readonly", False)):
        return False
    capabilities = tuple(getattr(profile, "capabilities", ()) or ())
    return any(
        item in capabilities
        for item in (
            "orders.place",
            "orders.place.requires_mandate",
            "orders.cancel",
            "runner.manage.requires_mandate",
        )
    ) or not bool(getattr(profile, "readonly", True))


def refuse_broker_write(profile: Any | None = None) -> dict[str, str] | None:
    """Return an error envelope when a broker write must be refused."""
    if not PAPER_ONLY:
        return None
    if profile is None:
        return {"status": "error", "error": LIVE_DISABLED_ERROR, "error_code": "paper_only"}
    environment = str(getattr(profile, "environment", "") or "")
    if environment == "live" or "live" in str(getattr(profile, "id", "")):
        return {"status": "error", "error": LIVE_DISABLED_ERROR, "error_code": "live_disabled"}
    if profile_places_broker_orders(profile):
        return {
            "status": "error",
            "error": BROKER_PAPER_DISABLED_ERROR,
            "error_code": "broker_paper_disabled",
        }
    return None


def refuse_profile_selection(profile: Any) -> str | None:
    """Return a refusal reason when a write-capable broker profile is selected."""
    if PAPER_ONLY and profile_places_broker_orders(profile):
        return PROFILE_DISABLED_ERROR
    return None
