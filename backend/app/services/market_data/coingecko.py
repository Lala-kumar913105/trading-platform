"""CoinGecko public market-data provider (BTC/INR fallback).

Verified endpoints:
  - Ticker:    GET https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=inr&include_last_updated_at=true
  - Candles:   NOT supported (fixed OHLC granularity only; cannot serve 5m/15m/1h/4h).
    Historical series available via /coins/bitcoin/market_chart for days ∈ {1,7,14,30,90,180,365}.

Requirements: no API key for free demo endpoints; rate-limited (~15 rpm).
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Sequence

from app.services.market_data.base import (
    Timeframe,
    Ticker,
    Candle,
    MarketDataProvider,
    _safe_decimal_from_any,
    _validate_decimal_positive,
)
from app.services.market_data.exceptions import (
    UnsupportedPairError,
    UnsupportedTimeframeError,
    InvalidMarketDataError,
    TransportError,
)
from app.services.market_data.transport import fetch_json, HttpResponse


class CoinGeckoProvider:
    """CoinGecko public REST provider (no API key required for free demo).

    Known limitations:
     - Simple price endpoint does NOT include volume, bid, ask.
     - Candles (OHLC) are NOT available via the free demo API;
       different granularity ranges apply (30m, 4h, 4d); those are excluded
       from this provider's interface per the Phase 3A scope (5m/15m/1h/4h only).
     - /coins/bitcoin/market_chart requires a rate-limited free tier; not used
       in this phase. The provider returns UNCERTAIN if called for candle data.
"""
    BASE_URL = "https://api.coingecko.com"

    def __init__(self, timeout_seconds: float = 5.0):
        self.timeout = timeout_seconds

    @property
    def name(self) -> str:
        return "coingecko"

    @property
    def supported_pairs(self) -> frozenset[str]:
        return frozenset(["BTCINR"])

    @property
    def supported_timeframes(self) -> frozenset[Timeframe]:
        # CoinGecko free demo does NOT serve intraday candles for these timeframes.
        # We only expose this provider for ticker lookups.
        return frozenset()

    def fetch_ticker(self, pair: str) -> Ticker:
        """Fetch BTC/INR ticker from CoinGecko simple price endpoint."""
        symbol = pair.upper()
        if symbol not in self.supported_pairs:
            raise UnsupportedPairError(f"CoinGecko does not support pair: {pair}")

        url = f"{self.BASE_URL}/api/v3/simple/price?ids=bitcoin&vs_currencies=inr&include_last_updated_at=true"

        resp: HttpResponse = fetch_json(url, timeout_seconds=self.timeout)
        data = resp.data

        if not isinstance(data, dict):
            raise InvalidMarketDataError(f"Expected dict from simple/price, got {type(data)}")

        coin_data = data.get("bitcoin")
        if not isinstance(coin_data, dict):
            raise InvalidMarketDataError(f"Expected 'bitcoin' key in simple/price response")

        raw_price = coin_data.get("inr")
        last_updated = coin_data.get("last_updated_at")

        if raw_price is None:
            raise InvalidMarketDataError("Missing 'inr' price in CoinGecko response")

        try:
            price = Decimal(str(raw_price))
            if price <= 0:
                raise InvalidMarketDataError(f"CoinGecko price must be positive: {price}")
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise InvalidMarketDataError(f"CoinGecko price not numeric: {exc}") from exc

        try:
            ts = int(last_updated)
        except (ValueError, TypeError):
            raise InvalidMarketDataError("Missing or malformed 'last_updated_at' in CoinGecko response")

        # Use current UTC time if timestamp seems unreasonably old
        now = int(datetime.now(timezone.utc).timestamp())
        # But we still return the timestamp from the API; the aggregator handles staleness

        return Ticker(
            pair="BTCINR",
            price=price,
            timestamp=ts,
            bid=None,
            ask=None,
            high_24h=None,
            low_24h=None,
            volume_24h=None,
            provider="coingecko",
        )

    def fetch_candles(
        self,
        pair: str,
        timeframe: Timeframe,
        limit: int = 100,
    ) -> Sequence[Candle]:
        """CoinGecko free demo does NOT support intraday candles.

        Raises UnsupportedTimeframeError per the requirement that every
        timeframe claimed must genuinely be supported.
        """
        raise UnsupportedTimeframeError(
            f"CoinGecko does not support intraday timeframe {timeframe} for BTC/INR"
        )
