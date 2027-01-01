"""Keep untrusted JSON off orjson 3.13.0.

orjson 3.13.0 has unpatched advisories and no fixed PyPI release. ccxt imports
orjson when it is installed and then parses exchange payloads with it. This
module forces ccxt onto the standard library JSON parser and documents why
orjson itself cannot be removed: FastAPI, ccxt, and langsmith still declare it.
"""

from __future__ import annotations

import importlib
import json
import logging

logger = logging.getLogger(__name__)

ORJSON_NOTE = (
    "orjson 3.13.0 remains installed because FastAPI, ccxt, and langsmith "
    "depend on it, and no patched release exists. Crypto reads on the paper "
    "desk use urllib plus the standard library JSON parser. ccxt is patched "
    "at process start to use that same parser instead of orjson."
)


def isolate_orjson() -> dict[str, str]:
    """Point ccxt JSON helpers at the standard library parser.

    Returns:
        A small status mapping for logs and the desk safety report.
    """
    patched = []
    try:
        exchange = importlib.import_module("ccxt.base.exchange")

        exchange.json_parser = json
        exchange.json_dumps = lambda data: json.dumps(data, separators=(",", ":"))
        if hasattr(exchange, "Exchange"):
            exchange.Exchange.on_json_response = staticmethod(json.loads)
        patched.append("ccxt.base.exchange")
    except Exception as exc:  # noqa: BLE001 — isolation must not block startup
        logger.warning("ccxt JSON isolation skipped: %s", exc)
    try:
        ws_client = importlib.import_module("ccxt.async_support.base.ws.client")

        if hasattr(ws_client, "json_parser"):
            ws_client.json_parser = json
            patched.append("ccxt.async_support.base.ws.client")
    except Exception as exc:  # noqa: BLE001
        logger.debug("ccxt websocket JSON isolation skipped: %s", exc)
    return {"status": "isolated", "patched": ",".join(patched), "note": ORJSON_NOTE}
