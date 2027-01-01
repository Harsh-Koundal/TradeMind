"""Strictly READ-ONLY Angel One SmartAPI market-data adapter.

Official Angel One SmartAPI endpoints used:
- POST /rest/auth/angelbroking/user/v1/loginByPassword   (session auth with TOTP)
- POST /rest/auth/angelbroking/jwt/v1/generateTokens     (JWT refresh)
- POST /rest/auth/angelbroking/user/v1/logout            (session close)
- POST /rest/secure/angelbroking/historical/v1/getCandleData (3 rps max)
- POST /rest/secure/angelbroking/market/v1/quote/        (1 rps max, up to 50 symbols/call)
- GET  https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json

Security guarantees:
- Only allowlisted auth and market-data paths are permitted.
- Any path containing order/position/portfolio keywords is blocked unconditionally
  with `ReadOnlyViolationError`.
- Redirects are disabled, hosts are allowlisted (HTTPS only), and response sizes are bounded.
- JSON floats are parsed directly into `Decimal` (`parse_float=Decimal`) to avoid precision loss.
- Credentials and JWT/feed tokens are never logged or returned in API payloads.
"""

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

import httpx
import pyotp

from trademind.core.config import (
    ALLOWED_ANGEL_ONE_API_HOSTS,
    ALLOWED_ANGEL_ONE_MASTER_HOSTS,
)
from trademind.core.errors import MarketDataProviderError, ReadOnlyViolationError
from trademind.core.logging import redact_text
from trademind.domain.enums import (
    AssetClass,
    CandleInterval,
    Currency,
    MarketDataProviderName,
)
from trademind.market_data.calendar import IST
from trademind.market_data.provider import (
    INTERVAL_MAX_DAYS_PER_REQUEST,
    MarketDataProvider,
    ProviderInstrument,
    ProviderMetadata,
    RawCandle,
    RawQuote,
    SymbolMappingRequest,
)
from trademind.market_data.resilience import (
    RateLimiter,
    RetryableError,
    RetryPolicy,
    execute_with_retry,
)

logger = logging.getLogger(__name__)

LOGIN_PATH = "/rest/auth/angelbroking/user/v1/loginByPassword"
REFRESH_PATH = "/rest/auth/angelbroking/jwt/v1/generateTokens"
LOGOUT_PATH = "/rest/auth/angelbroking/user/v1/logout"
CANDLE_DATA_PATH = "/rest/secure/angelbroking/historical/v1/getCandleData"
QUOTE_PATH = "/rest/secure/angelbroking/market/v1/quote/"

_ALLOWED_READONLY_POST_PATHS = frozenset(
    {
        LOGIN_PATH,
        REFRESH_PATH,
        LOGOUT_PATH,
        CANDLE_DATA_PATH,
        QUOTE_PATH,
    }
)

_FORBIDDEN_PATH_TOKENS = (
    "placeorder",
    "modifyorder",
    "cancelorder",
    "orderbook",
    "tradebook",
    "getltpdata",  # lives under /order/v1/; we use /market/v1/quote/ instead
    "/order/",
    "gtt",
    "rms",
    "holding",
    "position",
    "convertposition",
)

_AUTH_EXPIRED_ERROR_CODES = frozenset({"AG8001", "AG8002", "AG8003", "AB1010", "AB8050"})
_RATE_LIMIT_ERROR_CODES = frozenset({"AB1021"})

MAX_API_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_MASTER_RESPONSE_BYTES = 64 * 1024 * 1024  # 64 MiB

# In OpenAPIScripMaster.json NSE equity cash records appear as "NSE" or "nse_cm".
_NSE_EQUITY_SEGMENTS = frozenset({"NSE", "NSE_CM"})


def _parse_json_decimal(raw_bytes: bytes) -> Any:
    """Decode JSON while converting numeric floats directly into exact Decimals."""
    return json.loads(raw_bytes.decode("utf-8"), parse_float=Decimal)


def _to_decimal(value: Any, *, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must not be a boolean.")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, str)):
        try:
            return Decimal(str(value).strip())
        except InvalidOperation as exc:
            raise ValueError(f"{field} is not a valid decimal.") from exc
    raise ValueError(f"{field} has unsupported type {type(value).__name__}.")


def _to_optional_decimal(value: Any, *, field: str) -> Decimal | None:
    if value is None or value == "":
        return None
    return _to_decimal(value, field=field)


def _parse_exch_feed_time(value: Any) -> datetime | None:
    """Parse Angel One `exchFeedTime` (`DD-MMM-YYYY HH:MM:SS` IST) into UTC."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        dt_naive = datetime.strptime(cleaned, "%d-%b-%Y %H:%M:%S")
    except ValueError:
        return None
    return dt_naive.replace(tzinfo=IST).astimezone(UTC)


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        parsed = float(header_value.strip())
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _normalize_nse_symbol(trading_symbol: str, fallback_name: str) -> str:
    upper = trading_symbol.strip().upper()
    if upper.endswith("-EQ"):
        return upper[:-3]
    if upper.endswith("-BE"):
        return upper[:-3]
    return fallback_name.strip().upper() or upper


def _assert_read_only_path(path: str) -> None:
    lower = path.lower()
    if any(token in lower for token in _FORBIDDEN_PATH_TOKENS):
        raise ReadOnlyViolationError(path)
    if path not in _ALLOWED_READONLY_POST_PATHS:
        raise ReadOnlyViolationError(path)


class AngelOneSmartAPIProvider(MarketDataProvider):
    """Read-only market-data adapter for Angel One SmartAPI."""

    def __init__(
        self,
        *,
        api_key: str,
        client_code: str,
        pin: str,
        totp_secret: str,
        base_url: str = "https://apiconnect.angelone.in",
        scrip_master_url: str = (
            "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
        ),
        client_local_ip: str = "127.0.0.1",
        client_public_ip: str = "127.0.0.1",
        mac_address: str = "00:00:00:00:00:00",
        timeout_seconds: float = 10.0,
        historical_rps: float = 2.5,
        quote_rps: float = 1.0,
        max_quote_batch_size: int = 50,
        retry_policy: RetryPolicy | None = None,
        http_client: httpx.Client | None = None,
        historical_limiter: RateLimiter | None = None,
        quote_limiter: RateLimiter | None = None,
    ) -> None:
        self._validate_urls(base_url=base_url, scrip_master_url=scrip_master_url)

        self._api_key = api_key
        self._client_code = client_code
        self._pin = pin
        self._totp_secret = totp_secret
        self._base_url = base_url.rstrip("/")
        self._scrip_master_url = scrip_master_url
        self._client_local_ip = client_local_ip
        self._client_public_ip = client_public_ip
        self._mac_address = mac_address
        self._timeout = timeout_seconds
        self._max_quote_batch_size = max(1, min(max_quote_batch_size, 50))
        self._retry_policy = retry_policy or RetryPolicy()

        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
        )
        self._historical_limiter = historical_limiter or RateLimiter(min(historical_rps, 3.0))
        self._quote_limiter = quote_limiter or RateLimiter(min(quote_rps, 1.0))

        self._auth_lock = threading.Lock()
        self._jwt_token: str | None = None
        self._refresh_token: str | None = None

    @staticmethod
    def _validate_urls(*, base_url: str, scrip_master_url: str) -> None:
        parsed_api = urlparse(base_url)
        if parsed_api.scheme != "https" or parsed_api.hostname not in ALLOWED_ANGEL_ONE_API_HOSTS:
            raise ValueError("Angel One base_url must use HTTPS and an official API host.")
        parsed_master = urlparse(scrip_master_url)
        if (
            parsed_master.scheme != "https"
            or parsed_master.hostname not in ALLOWED_ANGEL_ONE_MASTER_HOSTS
        ):
            raise ValueError(
                "Angel One scrip_master_url must use HTTPS and an official master host."
            )

    @property
    def name(self) -> MarketDataProviderName:
        return MarketDataProviderName.ANGEL_ONE

    def get_metadata(self) -> ProviderMetadata:
        configured = all(
            bool(val and val.strip())
            for val in (self._api_key, self._client_code, self._pin, self._totp_secret)
        )
        return ProviderMetadata(
            name=self.name,
            display_name="Angel One SmartAPI (Read-Only Market Data)",
            read_only=True,
            requires_credentials=True,
            configured=configured,
        )

    def close(self) -> None:
        """Close the owned HTTP client (if created internally)."""
        if self._owns_client:
            self._client.close()

    def _base_headers(self, *, auth_token: str | None = None) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-UserType": "USER",
            "X-SourceID": "WEB",
            "X-ClientLocalIP": self._client_local_ip,
            "X-ClientPublicIP": self._client_public_ip,
            "X-MACAddress": self._mac_address,
            "X-PrivateKey": self._api_key,
        }
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        return headers

    def _read_bounded_body(self, response: httpx.Response, *, max_bytes: int) -> bytes:
        content_length = response.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > max_bytes:
                    raise MarketDataProviderError(
                        "Broker response exceeded maximum allowed size.",
                        code="RESPONSE_TOO_LARGE",
                    )
            except ValueError:
                pass
        body = response.content
        if len(body) > max_bytes:
            raise MarketDataProviderError(
                "Broker response exceeded maximum allowed size.",
                code="RESPONSE_TOO_LARGE",
            )
        return body

    def _send_post(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        auth_token: str | None = None,
        limiter: RateLimiter | None = None,
    ) -> dict[str, Any]:
        """Execute a strictly allowlisted read-only POST against SmartAPI."""
        _assert_read_only_path(path)
        url = f"{self._base_url}{path}"
        headers = self._base_headers(auth_token=auth_token)

        def _do_request() -> dict[str, Any]:
            if limiter is not None:
                limiter.acquire()
            try:
                response = self._client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                raise RetryableError(f"Timeout calling {path}: {exc}") from exc
            except httpx.RequestError as exc:
                raise RetryableError(f"Network error calling {path}: {exc}") from exc

            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            if response.status_code in {429, 502, 503, 504}:
                raise RetryableError(
                    f"Transient HTTP {response.status_code} from Angel One ({path}).",
                    retry_after_seconds=retry_after,
                )

            raw_bytes = self._read_bounded_body(response, max_bytes=MAX_API_RESPONSE_BYTES)
            text_snippet = raw_bytes.decode("utf-8", errors="replace").lower()
            if response.status_code == 403 and "exceeding access rate" in text_snippet:
                raise RetryableError(
                    "Angel One rate limit exceeded.",
                    retry_after_seconds=retry_after or 1.0,
                )

            if response.status_code >= 400:
                raise MarketDataProviderError(
                    f"Angel One HTTP {response.status_code} on {path}.",
                    code="BROKER_HTTP_ERROR",
                )

            try:
                parsed = _parse_json_decimal(raw_bytes)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise MarketDataProviderError(
                    f"Malformed JSON from Angel One ({path}).",
                    code="BROKER_MALFORMED_RESPONSE",
                ) from exc

            if not isinstance(parsed, dict):
                raise MarketDataProviderError(
                    f"Unexpected JSON shape from Angel One ({path}).",
                    code="BROKER_MALFORMED_RESPONSE",
                )

            error_code = str(parsed.get("errorcode") or "").strip().upper()
            message = redact_text(str(parsed.get("message") or ""))
            if error_code in _RATE_LIMIT_ERROR_CODES or "exceeding access rate" in message.lower():
                raise RetryableError(
                    f"Angel One rate limit ({error_code or '429'}).",
                    retry_after_seconds=retry_after or 1.0,
                )
            return parsed

        try:
            return execute_with_retry(
                _do_request,
                policy=self._retry_policy,
                operation_name=f"angel_one:{path}",
            )
        except RetryableError as exc:
            raise MarketDataProviderError(
                redact_text(str(exc)),
                code="BROKER_TRANSIENT_FAILURE",
                status_code=503,
            ) from exc

    def _authenticate(self, *, force_login: bool = False) -> str:
        """Obtain a valid JWT via refresh token or fresh TOTP login (in-memory only)."""
        with self._auth_lock:
            if not force_login and self._jwt_token:
                return self._jwt_token

            if not force_login and self._refresh_token:
                refresh_resp = self._send_post(
                    REFRESH_PATH,
                    {"refreshToken": self._refresh_token},
                )
                refresh_data = refresh_resp.get("data")
                if refresh_resp.get("status") is True and isinstance(refresh_data, dict):
                    new_jwt = str(refresh_data.get("jwtToken") or "").strip()
                    if new_jwt:
                        self._jwt_token = new_jwt
                        return self._jwt_token

            try:
                totp_code = pyotp.TOTP(self._totp_secret.strip()).now()
            except Exception as exc:
                raise MarketDataProviderError(
                    "Invalid Angel One TOTP secret configuration.",
                    code="BROKER_AUTH_CONFIG_ERROR",
                    status_code=500,
                ) from exc

            login_resp = self._send_post(
                LOGIN_PATH,
                {
                    "clientcode": self._client_code,
                    "password": self._pin,
                    "totp": totp_code,
                },
            )
            data = login_resp.get("data")
            if login_resp.get("status") is not True or not isinstance(data, dict):
                error_code = str(login_resp.get("errorcode") or "AUTH_FAILED")
                raise MarketDataProviderError(
                    f"Angel One authentication failed ({error_code}).",
                    code="BROKER_AUTH_FAILED",
                    status_code=502,
                )

            jwt_token = str(data.get("jwtToken") or "").strip()
            if not jwt_token:
                raise MarketDataProviderError(
                    "Angel One login response did not include jwtToken.",
                    code="BROKER_AUTH_FAILED",
                    status_code=502,
                )
            self._jwt_token = jwt_token
            self._refresh_token = str(data.get("refreshToken") or "").strip() or None
            logger.info("Authenticated Angel One SmartAPI read-only session")
            return jwt_token

    def _call_authenticated(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        limiter: RateLimiter,
    ) -> dict[str, Any]:
        token = self._authenticate()
        resp = self._send_post(path, payload, auth_token=token, limiter=limiter)
        error_code = str(resp.get("errorcode") or "").strip().upper()
        if resp.get("status") is not True and error_code in _AUTH_EXPIRED_ERROR_CODES:
            logger.info("Angel One JWT expired; refreshing read-only session")
            token = self._authenticate(force_login=True)
            resp = self._send_post(path, payload, auth_token=token, limiter=limiter)

        if resp.get("status") is not True:
            err_code = str(resp.get("errorcode") or "BROKER_ERROR")
            err_msg = redact_text(str(resp.get("message") or "Angel One request failed."))
            raise MarketDataProviderError(
                f"Angel One error ({err_code}): {err_msg}",
                code=f"BROKER_{err_code}",
            )
        return resp

    def logout(self) -> None:
        """Close the remote SmartAPI session if authenticated."""
        with self._auth_lock:
            token = self._jwt_token
            self._jwt_token = None
            self._refresh_token = None
        if not token:
            return
        try:
            self._send_post(LOGOUT_PATH, {"clientcode": self._client_code}, auth_token=token)
        except MarketDataProviderError:
            logger.warning("Failed to cleanly log out Angel One session")

    def discover_instruments(self, *, exchange: str = "NSE") -> list[ProviderInstrument]:
        """Download and parse official OpenAPIScripMaster.json for NSE cash equities."""
        target_exchange = exchange.strip().upper()
        if target_exchange != "NSE":
            return []

        def _fetch_master() -> Any:
            try:
                response = self._client.get(self._scrip_master_url)
            except httpx.TimeoutException as exc:
                raise RetryableError(f"Timeout downloading scrip master: {exc}") from exc
            except httpx.RequestError as exc:
                raise RetryableError(f"Network error downloading scrip master: {exc}") from exc
            if response.status_code in {429, 502, 503, 504}:
                raise RetryableError(
                    f"Transient HTTP {response.status_code} downloading scrip master."
                )
            if response.status_code >= 400:
                raise MarketDataProviderError(
                    f"Failed to download scrip master (HTTP {response.status_code}).",
                    code="SCRIP_MASTER_HTTP_ERROR",
                )
            raw = self._read_bounded_body(response, max_bytes=MAX_MASTER_RESPONSE_BYTES)
            return _parse_json_decimal(raw)

        try:
            rows = execute_with_retry(
                _fetch_master,
                policy=self._retry_policy,
                operation_name="angel_one:scrip_master",
            )
        except RetryableError as exc:
            raise MarketDataProviderError(
                redact_text(str(exc)),
                code="SCRIP_MASTER_UNAVAILABLE",
                status_code=503,
            ) from exc

        if not isinstance(rows, list):
            raise MarketDataProviderError(
                "Scrip master payload must be a JSON list.",
                code="SCRIP_MASTER_INVALID",
            )

        instruments: list[ProviderInstrument] = []
        seen_tokens: set[str] = set()
        for entry in rows:
            if not isinstance(entry, dict):
                continue
            exch_seg = str(entry.get("exch_seg") or "").strip().upper()
            inst_type = str(entry.get("instrumenttype") or "").strip().upper()
            trading_symbol = str(entry.get("symbol") or "").strip().upper()
            token = str(entry.get("token") or "").strip()

            if exch_seg not in _NSE_EQUITY_SEGMENTS or inst_type != "":
                continue
            if not token or token in seen_tokens or not trading_symbol.endswith("-EQ"):
                continue

            raw_name = str(entry.get("name") or "").strip()
            canonical_symbol = _normalize_nse_symbol(trading_symbol, raw_name)
            try:
                lot_size = max(1, int(str(entry.get("lotsize") or "1").strip()))
                # Angel One scrip master stores tick_size in paise (e.g. "5.000000" = INR 0.05).
                raw_tick = _to_optional_decimal(entry.get("tick_size"), field="tick_size")
                tick_size = (
                    (raw_tick / Decimal("100")).quantize(Decimal("0.0001"))
                    if raw_tick and raw_tick > 0
                    else Decimal("0.0500")
                )
            except (ValueError, InvalidOperation):
                continue

            seen_tokens.add(token)
            asset_class = AssetClass.ETF if canonical_symbol.endswith("BEES") else AssetClass.EQUITY
            instruments.append(
                ProviderInstrument(
                    provider=self.name,
                    symbol=canonical_symbol,
                    exchange="NSE",
                    exchange_segment="NSE",
                    trading_symbol=trading_symbol,
                    provider_token=token,
                    name=raw_name or canonical_symbol,
                    asset_class=asset_class,
                    currency=Currency.INR,
                    lot_size=lot_size,
                    tick_size=tick_size,
                    is_active=True,
                )
            )
        return instruments

    def fetch_historical_candles(
        self,
        instrument: SymbolMappingRequest,
        *,
        interval: CandleInterval,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[RawCandle]:
        """Fetch OHLCV candles from SmartAPI, automatically chunking max-day windows."""
        start = start_utc.astimezone(IST)
        end = end_utc.astimezone(IST)
        if end < start:
            return []

        max_days = INTERVAL_MAX_DAYS_PER_REQUEST[interval]
        chunk_span = timedelta(days=max_days)
        cursor = start
        candles: list[RawCandle] = []

        while cursor <= end:
            chunk_end = min(cursor + chunk_span, end)
            payload = {
                "exchange": instrument.exchange_segment.upper(),
                "symboltoken": instrument.provider_token,
                "interval": interval.value,
                "fromdate": cursor.strftime("%Y-%m-%d %H:%M"),
                "todate": chunk_end.strftime("%Y-%m-%d %H:%M"),
            }
            resp = self._call_authenticated(
                CANDLE_DATA_PATH,
                payload,
                limiter=self._historical_limiter,
            )
            data = resp.get("data") or []
            if isinstance(data, list):
                for row in data:
                    if not isinstance(row, list) or len(row) < 6:
                        continue
                    try:
                        open_time = datetime.fromisoformat(str(row[0]))
                        candles.append(
                            RawCandle(
                                symbol=instrument.symbol.upper(),
                                exchange=instrument.exchange.upper(),
                                interval=interval,
                                open_time=open_time,
                                open=_to_decimal(row[1], field="open"),
                                high=_to_decimal(row[2], field="high"),
                                low=_to_decimal(row[3], field="low"),
                                close=_to_decimal(row[4], field="close"),
                                volume=int(_to_decimal(row[5], field="volume")),
                                provider=self.name,
                            )
                        )
                    except (ValueError, TypeError):
                        logger.warning(
                            "Skipped malformed candle row from Angel One",
                            extra={"symbol": instrument.symbol, "interval": interval.value},
                        )
            cursor = chunk_end + timedelta(minutes=1)
        return candles

    def fetch_quotes(
        self,
        instruments: list[SymbolMappingRequest],
    ) -> tuple[list[RawQuote], list[str]]:
        """Fetch live FULL quotes in batches of up to 50 tokens at 1 rps."""
        if not instruments:
            return [], []

        quotes: list[RawQuote] = []
        unfetched: list[str] = []
        fetched_at = datetime.now(UTC)

        # Group by exchange segment and preserve token -> canonical symbol mapping.
        token_lookup: dict[tuple[str, str], str] = {}
        for item in instruments:
            token_lookup[(item.exchange_segment.upper(), item.provider_token)] = item.symbol.upper()

        for offset in range(0, len(instruments), self._max_quote_batch_size):
            batch = instruments[offset : offset + self._max_quote_batch_size]
            exchange_tokens: dict[str, list[str]] = {}
            for item in batch:
                seg = item.exchange_segment.upper()
                exchange_tokens.setdefault(seg, []).append(item.provider_token)

            resp = self._call_authenticated(
                QUOTE_PATH,
                {"mode": "FULL", "exchangeTokens": exchange_tokens},
                limiter=self._quote_limiter,
            )
            data = resp.get("data") or {}
            if not isinstance(data, dict):
                raise MarketDataProviderError(
                    "Unexpected quote payload structure from Angel One.",
                    code="BROKER_MALFORMED_RESPONSE",
                )

            for row in data.get("fetched") or []:
                if not isinstance(row, dict):
                    continue
                seg = str(row.get("exchange") or "NSE").strip().upper()
                token = str(row.get("symbolToken") or "").strip()
                symbol = token_lookup.get((seg, token)) or _normalize_nse_symbol(
                    str(row.get("tradingSymbol") or ""),
                    "",
                )
                try:
                    quotes.append(
                        RawQuote(
                            symbol=symbol,
                            exchange="NSE" if seg in _NSE_EQUITY_SEGMENTS else seg,
                            provider=self.name,
                            ltp=_to_decimal(row["ltp"], field="ltp"),
                            open=_to_optional_decimal(row.get("open"), field="open"),
                            high=_to_optional_decimal(row.get("high"), field="high"),
                            low=_to_optional_decimal(row.get("low"), field="low"),
                            close=_to_optional_decimal(row.get("close"), field="close"),
                            volume=(
                                int(_to_decimal(row["tradeVolume"], field="tradeVolume"))
                                if row.get("tradeVolume") is not None
                                else None
                            ),
                            net_change=_to_optional_decimal(
                                row.get("netChange"),
                                field="netChange",
                            ),
                            percent_change=_to_optional_decimal(
                                row.get("percentChange"),
                                field="percentChange",
                            ),
                            source_timestamp=_parse_exch_feed_time(row.get("exchFeedTime")),
                            fetched_at=fetched_at,
                        )
                    )
                except (KeyError, ValueError, TypeError):
                    unfetched.append(symbol)

            for item in data.get("unfetched") or []:
                if isinstance(item, dict):
                    seg = str(item.get("exchange") or "NSE").strip().upper()
                    token = str(item.get("symbolToken") or "").strip()
                    unfetched.append(token_lookup.get((seg, token), token or "UNKNOWN"))

        return quotes, unfetched
