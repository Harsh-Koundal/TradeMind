"""Tests for the strictly read-only Angel One SmartAPI market-data adapter."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pyotp
import pytest

from trademind.core.errors import ReadOnlyViolationError
from trademind.domain.enums import CandleInterval
from trademind.market_data.angel_one import (
    CANDLE_DATA_PATH,
    LOGIN_PATH,
    QUOTE_PATH,
    AngelOneSmartAPIProvider,
    _assert_read_only_path,
)
from trademind.market_data.provider import SymbolMappingRequest
from trademind.market_data.resilience import RateLimiter, RetryPolicy

TEST_TOTP_SECRET = pyotp.random_base32()


def _make_provider(handler: httpx.MockTransport) -> AngelOneSmartAPIProvider:
    client = httpx.Client(transport=handler, follow_redirects=False)
    return AngelOneSmartAPIProvider(
        api_key="test-api-key",
        client_code="A12345",
        pin="1234",
        totp_secret=TEST_TOTP_SECRET,
        http_client=client,
        retry_policy=RetryPolicy(max_retries=2, base_delay_seconds=0.0, jitter_ratio=0.0),
        historical_limiter=RateLimiter(1000.0, sleep=lambda _s: None),
        quote_limiter=RateLimiter(1000.0, sleep=lambda _s: None),
    )


@pytest.mark.parametrize(
    "blocked_path",
    [
        "/rest/secure/angelbroking/order/v1/placeOrder",
        "/rest/secure/angelbroking/order/v1/modifyOrder",
        "/rest/secure/angelbroking/order/v1/cancelOrder",
        "/rest/secure/angelbroking/order/v1/getOrderBook",
        "/rest/secure/angelbroking/order/v1/getLtpData",
        "/rest/secure/angelbroking/gtt/v1/createRule",
        "/rest/secure/angelbroking/portfolio/v1/getHolding",
        "/rest/secure/angelbroking/unknown/endpoint",
    ],
)
def test_angel_one_blocks_all_order_and_non_allowlisted_endpoints(blocked_path: str) -> None:
    with pytest.raises(ReadOnlyViolationError):
        _assert_read_only_path(blocked_path)


def test_angel_one_rejects_untrusted_or_http_urls() -> None:
    with pytest.raises(ValueError, match="official API host"):
        AngelOneSmartAPIProvider(
            api_key="k",
            client_code="c",
            pin="p",
            totp_secret=TEST_TOTP_SECRET,
            base_url="http://apiconnect.angelone.in",
        )
    with pytest.raises(ValueError, match="official API host"):
        AngelOneSmartAPIProvider(
            api_key="k",
            client_code="c",
            pin="p",
            totp_secret=TEST_TOTP_SECRET,
            base_url="https://evil.example.com",
        )


def test_discover_instruments_parses_nse_cm_and_converts_paise_tick() -> None:
    master_payload = [
        {
            "token": "2885",
            "symbol": "RELIANCE-EQ",
            "name": "RELIANCE",
            "exch_seg": "nse_cm",
            "instrumenttype": "",
            "lotsize": "1",
            "tick_size": "5.000000",
        },
        {
            "token": "3045",
            "symbol": "SBIN-EQ",
            "name": "SBIN",
            "exch_seg": "NSE",
            "instrumenttype": "",
            "lotsize": "1",
            "tick_size": "5.000000",
        },
        # Must be ignored: derivative option
        {
            "token": "58784",
            "symbol": "NIFTY28OCT2524400CE",
            "name": "NIFTY",
            "exch_seg": "NFO",
            "instrumenttype": "OPTIDX",
            "lotsize": "75",
            "tick_size": "5.000000",
        },
        # Must be ignored: non -EQ series
        {
            "token": "9999",
            "symbol": "XYZ-BE",
            "name": "XYZ",
            "exch_seg": "NSE",
            "instrumenttype": "",
            "lotsize": "1",
            "tick_size": "5.000000",
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.host == "margincalculator.angelbroking.com"
        return httpx.Response(200, json=master_payload)

    provider = _make_provider(httpx.MockTransport(handler))
    instruments = provider.discover_instruments(exchange="NSE")
    assert len(instruments) == 2
    assert instruments[0].symbol == "RELIANCE"
    assert instruments[0].provider_token == "2885"
    assert instruments[0].tick_size == Decimal("0.0500")
    assert instruments[1].symbol == "SBIN"


def test_historical_candles_auth_chunking_decimal_and_rate_limit_retry() -> None:
    calls: list[str] = []
    candle_attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal candle_attempts
        calls.append(request.url.path)

        if request.url.path == LOGIN_PATH:
            body = json.loads(request.content.decode())
            assert body["clientcode"] == "A12345"
            assert len(body["totp"]) == 6
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": {"jwtToken": "jwt-v1", "refreshToken": "ref-v1"},
                },
            )

        if request.url.path == CANDLE_DATA_PATH:
            candle_attempts += 1
            if candle_attempts == 1:
                return httpx.Response(
                    403,
                    text="Access denied because of exceeding access rate",
                )
            assert request.headers["Authorization"] == "Bearer jwt-v1"
            return httpx.Response(
                200,
                content=(
                    b'{"status":true,"message":"SUCCESS","errorcode":"","data":['
                    b'["2027-01-01T09:15:00+05:30",1234.10,1235.30,1230.05,1234.25,1000]'
                    b"]}"
                ),
                headers={"Content-Type": "application/json"},
            )

        raise AssertionError(f"Unexpected path: {request.url.path}")

    provider = _make_provider(httpx.MockTransport(handler))
    req = SymbolMappingRequest(
        symbol="SBIN",
        exchange="NSE",
        exchange_segment="NSE",
        provider_token="3045",
        trading_symbol="SBIN-EQ",
    )
    # 45 days for ONE_MINUTE requires 2 chunks (max 30 days/request).
    candles = provider.fetch_historical_candles(
        req,
        interval=CandleInterval.ONE_MINUTE,
        start_utc=datetime(2026, 11, 15, 3, 45, tzinfo=UTC),
        end_utc=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    assert calls.count(LOGIN_PATH) == 1
    assert calls.count(CANDLE_DATA_PATH) == 3  # 1 rate-limited retry + 2 chunks
    assert len(candles) == 2
    assert isinstance(candles[0].open, Decimal)
    assert candles[0].open == Decimal("1234.10")


def test_fetch_quotes_batches_50_handles_unfetched_and_reauths_on_expired_jwt() -> None:
    quote_calls = 0
    login_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal quote_calls, login_calls
        if request.url.path == LOGIN_PATH:
            login_calls += 1
            return httpx.Response(
                200,
                json={"status": True, "data": {"jwtToken": f"jwt-v{login_calls}"}},
            )
        if request.url.path == QUOTE_PATH:
            quote_calls += 1
            payload = json.loads(request.content.decode())
            assert payload["mode"] == "FULL"
            tokens = payload["exchangeTokens"]["NSE"]
            if quote_calls == 1:
                return httpx.Response(
                    200,
                    json={"status": False, "errorcode": "AG8001", "message": "Invalid Token"},
                )
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": {
                        "fetched": [
                            {
                                "exchange": "NSE",
                                "symbolToken": tokens[0],
                                "tradingSymbol": f"SYM{tokens[0]}-EQ",
                                "ltp": "1500.25",
                                "open": "1490.00",
                                "high": "1510.00",
                                "low": "1485.00",
                                "close": "1495.00",
                                "tradeVolume": 250000,
                                "netChange": "5.25",
                                "percentChange": "0.35",
                                "exchFeedTime": "01-Jan-2027 11:30:00",
                            }
                        ],
                        "unfetched": (
                            [{"exchange": "NSE", "symbolToken": tokens[1]}]
                            if len(tokens) > 1
                            else []
                        ),
                    },
                },
            )
        raise AssertionError(f"Unexpected path: {request.url.path}")

    provider = _make_provider(httpx.MockTransport(handler))
    reqs = [
        SymbolMappingRequest(
            symbol=f"SYM{i}",
            exchange="NSE",
            exchange_segment="NSE",
            provider_token=str(i),
            trading_symbol=f"SYM{i}-EQ",
        )
        for i in range(1, 53)  # 52 symbols -> 2 batches (50 + 2)
    ]
    quotes, unfetched = provider.fetch_quotes(reqs)
    assert login_calls == 2  # initial + refresh on AG8001
    assert quote_calls == 3  # 1 expired + batch1 + batch2
    assert len(quotes) == 2
    assert quotes[0].ltp == Decimal("1500.25")
    assert quotes[0].source_timestamp == datetime(2027, 1, 1, 6, 0, tzinfo=UTC)
    assert unfetched == ["SYM2", "SYM52"]
