"""Market-data specific exceptions.

Error messages are safe to surface to API clients: they never contain API
keys, secrets, or full internal tracebacks. The HTTP transport layer redacts
anything that looks like a credential parameter before it is embedded in a
message.
"""


class MarketDataError(Exception):
    """Base exception for all market-data errors."""


class UnsupportedPairError(MarketDataError):
    """Requested trading pair is not supported by any verified provider."""


class UnsupportedTimeframeError(MarketDataError):
    """Requested timeframe is not genuinely supported by a provider."""


class InvalidMarketDataError(MarketDataError):
    """Provider response was malformed, incomplete, or financially invalid."""


class TransportError(MarketDataError):
    """Network / HTTP / JSON-decoding failure at the transport level."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class ProviderUnavailableError(MarketDataError):
    """No provider could serve the request (all failed, unsupported, or stale-only).

    Carries sanitized per-provider error information so callers can surface
    *why* data is unavailable without exposing secrets or tracebacks.
    """

    def __init__(self, message: str, provider_errors: list[dict] | None = None):
        super().__init__(message)
        self.provider_errors = provider_errors or []

    @property
    def provider_summary(self) -> str:
        if not self.provider_errors:
            return str(self)
        details = "; ".join(
            f"{err.get('provider', 'unknown')}: {err.get('error', 'unavailable')}"
            for err in self.provider_errors
        )
        return f"{self} [{details}]"
