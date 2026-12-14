"""Robust synchronous HTTP transport for market data providers (stdlib-based).

Provides timeout control, connection safety, credential scrubbing from URLs,
and clean mapping into TransportError and ProviderUnavailableError.
"""
from dataclasses import dataclass
import json
import logging
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
from urllib.request import Request, urlopen

from app.services.market_data.exceptions import TransportError

logger = logging.getLogger(__name__)

# Redact keys/secrets in query parameters for safe logging
_SENSITIVE_PARAM_RE = re.compile(
    r"(api[_-]?key|secret|token|password|auth|sig)", re.IGNORECASE
)


def redact_url(url: str) -> str:
    """Scrub potential credentials from URL query strings before logging."""
    try:
        parsed = urlparse(url)
        if not parsed.query:
            return url
        qsl = parse_qsl(parsed.query, keep_blank_values=True)
        scrubbed = []
        for k, v in qsl:
            if _SENSITIVE_PARAM_RE.search(k):
                scrubbed.append((k, "[REDACTED]"))
            else:
                scrubbed.append((k, v))
        new_query = urlencode(scrubbed)
        return urlunparse(parsed._replace(query=new_query))
    except Exception:
        return "[INVALID_URL]"


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    data: Any  # Parsed JSON or raw text


def fetch_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 5.0,
) -> HttpResponse:
    """Perform a synchronous HTTP GET request, parsing JSON with strict timeout.

    Raises:
        TransportError: On connection timeout, network error, invalid JSON, or HTTP error.
    """
    safe_url = redact_url(url)
    hdrs = {"User-Agent": "ZivolfTradingPlatform/3.0", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)

    req = Request(url, headers=hdrs, method="GET")
    try:
        with urlopen(req, timeout=timeout_seconds) as response:
            status = response.getcode()
            raw_bytes = response.read()
            text_body = raw_bytes.decode("utf-8", errors="replace")
            try:
                parsed = json.loads(text_body) if text_body.strip() else {}
            except json.JSONDecodeError as jerr:
                logger.error(f"Malformed JSON from {safe_url}: {jerr}")
                raise TransportError(f"Provider returned invalid JSON: {jerr}", status_code=status)
            return HttpResponse(status_code=status, data=parsed)
    except HTTPError as herr:
        code = herr.code
        err_msg = f"HTTP {code} from {safe_url}"
        logger.warning(err_msg)
        raise TransportError(err_msg, status_code=code)
    except URLError as uerr:
        reason = getattr(uerr, "reason", str(uerr))
        err_msg = f"Network connection error to {safe_url}: {reason}"
        logger.warning(err_msg)
        raise TransportError(err_msg)
    except TimeoutError:
        err_msg = f"Timeout ({timeout_seconds}s) while connecting to {safe_url}"
        logger.warning(err_msg)
        raise TransportError(err_msg)
    except Exception as exc:
        err_msg = f"Unexpected transport error for {safe_url}: {type(exc).__name__}"
        logger.error(err_msg, exc_info=True)
        raise TransportError(err_msg)
