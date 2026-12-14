from app.services.market_data.base import (
    Ticker,
    Candle,
    Timeframe,
    _validate_decimal_positive,
    _validate_decimal_nonneg,
    _validate_ticker_price,
    _safe_decimal_from_any,
)
from app.services.market_data.wazirx import WazirxProvider
from app.services.market_data.coingecko import CoinGeckoProvider
from app.services.market_data.aggregator import (
    AggregatorResult,
    aggregate_market_data,
)
from app.services.market_data.exceptions import (
    MarketDataError,
    UnsupportedPairError,
    UnsupportedTimeframeError,
    InvalidMarketDataError,
    TransportError,
    ProviderUnavailableError,
)
from app.services.market_data.transport import fetch_json
