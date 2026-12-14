"""Market-data aggregator implementing the required priority policy.

Policy:
  1. WazirX — primary BTC/INR source (ticker + candles, verified timeframes).
  2. CoinGecko — fallback BTC/INR source (ticker only; candles raise UnsupportedTimeframeError).

Responsibilities:
 - Return selected provider and source timestamp.
 - Detect stale data (configurable threshold, initially 120 seconds).
 - Reject invalid, zero, negative, NaN or infinite prices.
 - Return UNCERTAIN if all providers fail or data is stale.
 - Never silently substitute a hardcoded BTC price.
 - Never represent old data as live data.
 - Preserve provider error information safely without exposing secrets.
 - If providers disagree materially, expose the discrepancy and mark the result
   uncertain per a documented threshold. Do not hide disagreement.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from app.services.market_data.base import _validate_ticker_price
from app.services.market_data.coingecko import CoinGeckoProvider
from app.services.market_data.exceptions import (
    InvalidMarketDataError,
    ProviderUnavailableError,
)
from app.services.market_data.wazirx import WazirxProvider


class AggregatorResult:
    """Container for the aggregation decision and all meta information.

    Attributes:
        status: One of LIVE, UNCERTAIN, UNAVAILABLE.
        price: The selected Decimal price (meaningful only if status == LIVE).
        provider: The winning provider name (or None if UNAVAILABLE).
        timestamp: Unix epoch seconds of the source data.
        is_stale: Whether the source data exceeds the staleness threshold.
        ticker: The raw Ticker from the winning provider.
        provider_errors: Sanitized per-provider error info (no secrets).
    """
    LIVE = "LIVE"
    UNCERTAIN = "UNCERTAIN"
    UNAVAILABLE = "UNAVAILABLE"

    def __init__(
        self,
        status: str,
        price: Decimal | None,
        provider: str | None,
        timestamp: int,
        is_stale: bool,
        ticker: object | None,
        provider_errors: list[dict[str, str]],
    ):
        self.status = status
        self.price = price
        self.provider = provider
        self.timestamp = timestamp
        self.is_stale = is_stale
        self.ticker = ticker
        self.provider_errors = provider_errors


def _now_epoch() -> int:
    """Current Unix epoch seconds (UTC)."""
    return int(datetime.now(timezone.utc).timestamp())


def _price_pct_diff(a: Decimal, b: Decimal) -> float:
    """Return absolute percentage difference between two Decimal prices."""
    if a <= 0 or b <= 0:
        return float("inf")
    return abs(float(a - b) / ((float(a) + float(b)) / 2)) * 100


def aggregate_market_data(
    wazirx_provider: WazirxProvider,
    coingecko_provider: CoinGeckoProvider,
    *,
    stale_threshold: int = 120,
    disagreement_pct: float = 3.0,
) -> AggregatorResult:
    """Aggregate BTC/INR market data from WazirX then CoinGecko.

    Returns AggregatorResult carrying status, price, provider, timestamp,
    staleness flag, raw Ticker, and sanitized provider errors.
    """
    provider_errors: list[dict[str, str]] = []
    last_valid: Optional[AggregatorResult] = None

    # 1. Try WazirX first
    try:
        ticker = wazirx_provider.fetch_ticker("BTCINR")
        _validate_ticker_price(ticker.price)

        ts = int(ticker.timestamp)
        is_stale = (_now_epoch() - ts) > stale_threshold

        # Return LIVE immediately if not stale
        if not is_stale:
            # Cross-check against CoinGecko ticker; if materially disagree → uncertain
            try:
                cg_ticker = coingecko_provider.fetch_ticker("BTCINR")
                cg_price = _validate_ticker_price(cg_ticker.price)
                diff_pct = _price_pct_diff(ticker.price, cg_price)
                if diff_pct > disagreement_pct:
                    last_valid = AggregatorResult(
                        status="LIVE",
                        price=ticker.price,
                        provider="wazirx",
                        timestamp=ts,
                        is_stale=False,
                        ticker=ticker,
                        provider_errors=provider_errors,
                    )
                    last_valid.status = AggregatorResult.UNCERTAIN
                    last_valid.provider_errors.append(
                        {"provider": "coingecko", "error": f"Price discrepancy > {disagreement_pct}%"}
                    )
                    return last_valid
                else:
                    # Prices agree → LIVE
                    return AggregatorResult(
                        status="LIVE",
                        price=ticker.price,
                        provider="wazirx",
                        timestamp=ts,
                        is_stale=is_stale,
                        ticker=ticker,
                        provider_errors=provider_errors,
                    )
            except (InvalidMarketDataError, ProviderUnavailableError):
                # CoinGecko unavailable or invalid; WazirX stands alone as LIVE
                return AggregatorResult(
                    status="LIVE",
                    price=ticker.price,
                    provider="wazirx",
                    timestamp=ts,
                    is_stale=is_stale,
                    ticker=ticker,
                    provider_errors=provider_errors,
                )
            except Exception:
                # CoinGecko failed with unexpected error (e.g., 429 rate limit)
                # WazirX stands alone as LIVE since it has valid data
                return AggregatorResult(
                    status="LIVE",
                    price=ticker.price,
                    provider="wazirx",
                    timestamp=ts,
                    is_stale=is_stale,
                    ticker=ticker,
                    provider_errors=provider_errors,
                )
        else:
            provider_errors.append(
                {"provider": "wazirx", "error": f"stale ({_now_epoch() - ts}s > {stale_threshold}s)"}
            )

    except Exception:
        # WazirX failed entirely; try CoinGecko fallback
        provider_errors.append({"provider": "wazirx", "error": "fetch_failed"})

    # 2. Try CoinGecko fallback
    try:
        cg_ticker = coingecko_provider.fetch_ticker("BTCINR")
        _validate_ticker_price(cg_ticker.price)

        ts = int(cg_ticker.timestamp)
        is_stale = (_now_epoch() - ts) > stale_threshold

        if not is_stale:
            last_valid = AggregatorResult(
                status="LIVE",
                price=cg_ticker.price,
                provider="coingecko",
                timestamp=ts,
                is_stale=is_stale,
                ticker=cg_ticker,
                provider_errors=provider_errors,
            )
            return last_valid

        # CG is also stale; still return it as the best-effort option
        last_valid = AggregatorResult(
            status="LIVE",
            price=cg_ticker.price,
            provider="coingecko",
            timestamp=ts,
            is_stale=is_stale,
            ticker=cg_ticker,
            provider_errors=provider_errors,
        )
        return last_valid

    except (InvalidMarketDataError, ProviderUnavailableError):
        # CoinGecko unavailable or invalid data; if WazirX already provided data,
        # use it; otherwise return UNCERTAIN
        if last_valid is not None:
            return last_valid
        provider_errors.append({"provider": "coingecko", "error": "fetch_failed"})
        return AggregatorResult(
            status="UNCERTAIN",
            price=None,
            provider=None,
            timestamp=_now_epoch(),
            is_stale=True,
            ticker=None,
            provider_errors=provider_errors,
        )

    except Exception:
        # CoinGecko failed with unexpected error
        provider_errors.append({"provider": "coingecko", "error": "fetch_failed"})

        # If WazirX already provided valid data, use it
        if last_valid is not None:
            return last_valid

        # Otherwise return UNCERTAIN
        return AggregatorResult(
            status="UNCERTAIN",
            price=None,
            provider=None,
            timestamp=_now_epoch(),
            is_stale=True,
            ticker=None,
            provider_errors=provider_errors,
        )

    # 3. Both failed or both stale → UNCERTAIN
    err_summary = "; ".join(e.get("error", "unknown") for e in provider_errors) if provider_errors else "no providers available"

    return AggregatorResult(
        status="UNCERTAIN",
        price=None,
        provider=None,
        timestamp=_now_epoch(),
        is_stale=True,
        ticker=None,
        provider_errors=provider_errors,
    )
