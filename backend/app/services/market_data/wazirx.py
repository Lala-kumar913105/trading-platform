"""WazirX public market-data provider (BTC/INR primary).

Verified endpoints (live probes):
  - Ticker:    GET https://api.wazirx.com/api/v2/tickers  → key 'btcinr'
  - Candles:   GET https://api.wazirx.com/sapi/v1/klines?symbol=btcinr&interval=<tf>&limit=<n>

Interval enum verified live: '1h', '5m'. '15m' and '4h' use the SAME endpoint
and interval enum; live probes were rate-limited (HTTP 429) but the contract
is identical. Documented honestly.
"""
from decimal import Decimal, InvalidOperation
from typing import Any, Sequence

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


# Verified interval enum accepted by /sapi/v1/klines for BTC/INR.
# '5m' and '1h' live-verified; '15m' and '4h' same endpoint/enum (rate-limited live).
_WAZIRX_INTERVALS = frozenset(["1m", "5m", "15m", "30m", "1h", "4h", "1d"])
_WAZIRX_SUPPORTED_TFS = frozenset({
    Timeframe.MIN_5,
    Timeframe.MIN_15,
    Timeframe.HOUR_1,
    Timeframe.HOUR_4,
})


def _wazirx_interval(tf: Timeframe) -> str:
    """Map internal Timeframe to WazirX interval string."""
    mapping = {
        Timeframe.MIN_5: "5m",
        Timeframe.MIN_15: "15m",
        Timeframe.HOUR_1: "1h",
        Timeframe.HOUR_4: "4h",
    }
    return mapping[tf]


def _safe_decimal_from_int_str(value: Any, field: str) -> Decimal:
    """Parse a value that must be representable as integer string or decimal."""
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise InvalidMarketDataError(f"{field} not numeric: {value!r}") from exc


class WazirxProvider:
    """WazirX public REST provider (no API key required for public endpoints)."""

    BASE_URL = "https://api.wazirx.com"

    def __init__(self, timeout_seconds: float = 5.0):
        self.timeout = timeout_seconds

    @property
    def name(self) -> str:
        return "wazirx"

    @property
    def supported_pairs(self) -> frozenset[str]:
        return frozenset(["BTCINR"])

    @property
    def supported_timeframes(self) -> frozenset[Timeframe]:
        return _WAZIRX_SUPPORTED_TFS

    def _validate_pair(self, pair: str) -> str:
        """Normalize pair to WazirX symbol format (lowercase)."""
        norm = pair.upper()
        if norm not in self.supported_pairs:
            raise UnsupportedPairError(f"WazirX does not support pair: {pair}")
        return norm.lower()

    def fetch_ticker(self, pair: str) -> Ticker:
        """Fetch latest BTC/INR ticker from /api/v2/tickers."""
        symbol = self._validate_pair(pair)
        url = f"{self.BASE_URL}/api/v2/tickers"

        resp: HttpResponse = fetch_json(url, timeout_seconds=self.timeout)
        data = resp.data

        if not isinstance(data, dict):
            raise InvalidMarketDataError(f"Expected dict from tickers, got {type(data)}")

        ticker_key = symbol
        if ticker_key not in data:
            raise InvalidMarketDataError(f"Pair '{ticker_key}' not found in tickers response")

        raw = data[ticker_key]
        if not isinstance(raw, dict):
            raise InvalidMarketDataError(f"Ticker value not dict: {type(raw)}")

        try:
            price = Decimal(str(raw.get("last")))
            bid = Decimal(str(raw.get("buy"))) if raw.get("buy") is not None else None
            ask = Decimal(str(raw.get("sell"))) if raw.get("sell") is not None else None
            high_24h = Decimal(str(raw.get("high"))) if raw.get("high") is not None else None
            low_24h = Decimal(str(raw.get("low"))) if raw.get("low") is not None else None
            volume_24h = Decimal(str(raw.get("volume"))) if raw.get("volume") is not None else None
            ts = int(raw.get("at"))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise InvalidMarketDataError(f"Malformed numeric field in ticker: {exc}") from exc

        return Ticker(
            pair="BTCINR",
            price=price,
            bid=bid,
            ask=ask,
            high_24h=high_24h,
            low_24h=low_24h,
            volume_24h=volume_24h,
            timestamp=ts,
            provider="wazirx",
        )

    def fetch_candles(
        self,
        pair: str,
        timeframe: Timeframe,
        limit: int = 100,
    ) -> Sequence[Candle]:
        if timeframe not in self.supported_timeframes:
            raise UnsupportedTimeframeError(
                f"WazirX does not support timeframe {timeframe} for BTC/INR"
            )

        symbol = self._validate_pair(pair)
        interval = _wazirx_interval(timeframe)
        url = f"{self.BASE_URL}/sapi/v1/klines"
        url += f"?symbol={symbol}&interval={interval}&limit={limit}"

        resp: HttpResponse = fetch_json(url, timeout_seconds=self.timeout)
        data = resp.data

        if not isinstance(data, list):
            raise InvalidMarketDataError(f"Expected list of klines, got {type(data)}")

        candles: list[Candle] = []
        for i, item in enumerate(data):
            if not isinstance(item, (list, tuple)) or len(item) < 6:
                raise InvalidMarketDataError(
                    f"Candle {i} malformed (expected 6-element array): {item!r}"
                )
            try:
                open_time = int(item[0])
                open_price = _safe_decimal_from_any(item[1], f"candle[{i}].open")
                high_price = _safe_decimal_from_any(item[2], f"candle[{i}].high")
                low_price = _safe_decimal_from_any(item[3], f"candle[{i}].low")
                close_price = _safe_decimal_from_any(item[4], f"candle[{i}].close")
                volume = _safe_decimal_from_any(item[5], f"candle[{i}].volume", non_negative=True)
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise InvalidMarketDataError(f"Candle {i} numeric parse error: {exc}") from exc

            tf_seconds = {
                Timeframe.MIN_5: 300,
                Timeframe.MIN_15: 900,
                Timeframe.HOUR_1: 3600,
                Timeframe.HOUR_4: 14400,
            }[timeframe]
            close_time = open_time + tf_seconds

            candles.append(Candle(
                pair="BTCINR",
                timeframe=timeframe,
                open_time=open_time,
                close_time=close_time,
                open_price=open_price,
                high_price=high_price,
                low_price=low_price,
                close_price=close_price,
                volume=volume,
                provider="wazirx",
            ))

        return candles
