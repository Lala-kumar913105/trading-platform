"""Provider-independent market data interface.

All monetary values use Decimal. NaN/Infinity/negative prices are rejected
at the validation layer. Volume is allowed to be zero or positive.
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional, Sequence

from app.services.market_data.exceptions import (
    InvalidMarketDataError,
    UnsupportedPairError,
    UnsupportedTimeframeError,
)


class Timeframe(str, Enum):
    """Supported candle timeframes (verified per-provider)."""
    MIN_5 = "5m"
    MIN_15 = "15m"
    HOUR_1 = "1h"
    HOUR_4 = "4h"

    @classmethod
    def from_string(cls, value: str) -> "Timeframe":
        try:
            return cls(value.lower())
        except ValueError:
            raise UnsupportedTimeframeError(f"Unsupported timeframe: {value}")


@dataclass(frozen=True)
class Ticker:
    """Latest market snapshot for a trading pair."""
    pair: str                    # e.g. "BTCINR"
    price: Decimal               # Last traded price (quote currency per base unit)
    timestamp: int               # Unix epoch seconds (UTC)
    provider: str                # Provider identifier, e.g. "wazirx"
    bid: Optional[Decimal] = None
    ask: Optional[Decimal] = None
    high_24h: Optional[Decimal] = None
    low_24h: Optional[Decimal] = None
    volume_24h: Optional[Decimal] = None

    def is_stale(self, max_age_seconds: int, now: int | None = None) -> bool:
        """Return True if the snapshot is older than max_age_seconds."""
        if now is None:
            now = int(datetime.now(timezone.utc).timestamp())
        return (now - self.timestamp) > max_age_seconds


@dataclass(frozen=True)
class Candle:
    """OHLCV candle for a given timeframe."""
    pair: str
    timeframe: Timeframe
    open_time: int               # Unix epoch seconds (UTC) - start of candle
    close_time: int              # Unix epoch seconds (UTC) - end of candle (exclusive)
    open_price: Decimal
    high_price: Decimal
    low_price: Decimal
    close_price: Decimal
    volume: Decimal
    provider: str


class MarketDataProvider(ABC):
    """Abstract market data provider interface.

    Implementations must be thread-safe (stateless preferred). All monetary
    values are returned as Decimal after validation.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique provider identifier, e.g. 'wazirx' or 'coingecko'."""

    @property
    @abstractmethod
    def supported_pairs(self) -> frozenset[str]:
        """Pairs the provider can serve (uppercase, e.g. {'BTCINR'})."""

    @property
    @abstractmethod
    def supported_timeframes(self) -> frozenset[Timeframe]:
        """Timeframes the provider genuinely supports."""

    @abstractmethod
    def fetch_ticker(self, pair: str) -> "Ticker":
        """Return latest snapshot for the pair. Raises on any failure."""

    @abstractmethod
    def fetch_candles(
        self,
        pair: str,
        timeframe: Timeframe,
        limit: int = 100,
    ) -> Sequence[Candle]:
        """Return recent candles for the pair and timeframe.

        Raises UnsupportedTimeframeError if the timeframe is not in
        supported_timeframes.
        """


def _validate_decimal_positive(value: Decimal, field_name: str = "value") -> Decimal:
    """Validate that a Decimal is finite and strictly positive."""
    try:
        if value.is_nan() or value.is_infinite() or value <= 0:
            raise InvalidMarketDataError(f"{field_name} must be finite positive: {value}")
    except (InvalidOperation, AttributeError):
        raise InvalidMarketDataError(f"{field_name} is not a valid Decimal: {value!r}")
    return value


def _validate_decimal_nonneg(value: Decimal, field_name: str = "value") -> Decimal:
    """Validate that a Decimal is finite and >= 0."""
    try:
        if value.is_nan() or value.is_infinite() or value < 0:
            raise InvalidMarketDataError(f"{field_name} must be finite non-negative: {value}")
    except (InvalidOperation, AttributeError):
        raise InvalidMarketDataError(f"{field_name} is not a valid Decimal: {value!r}")
    return value


def _safe_decimal_from_any(value: Any, field_name: str, non_negative: bool = False) -> Decimal:
    """Convert any numeric-like value to Decimal, then validate."""
    try:
        # json loads int/float/Decimal; string numeric is also common
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise InvalidMarketDataError(f"{field_name} not numeric: {value!r}") from exc

    if non_negative:
        return _validate_decimal_nonneg(d, field_name)
    return _validate_decimal_positive(d, field_name)


def _validate_ticker_price(price: Decimal) -> Decimal:
    """Strict guard: must be positive, finite Decimal."""
    try:
        if price.is_nan() or price.is_infinite() or price <= 0:
            raise InvalidMarketDataError
    except (InvalidOperation, AttributeError):
        raise InvalidMarketDataError
    return price
