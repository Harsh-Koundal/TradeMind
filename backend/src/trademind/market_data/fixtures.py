"""Deterministic offline fixture provider for local Phase 1 development & tests.

IMPORTANT: Fixture prices and candles are deterministic synthetic test series generated
strictly for software verification when broker credentials are absent. They do NOT
represent live or historical market prices.
"""

from datetime import UTC, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from hashlib import sha256

from trademind.domain.enums import (
    AssetClass,
    CandleInterval,
    Currency,
    MarketDataProviderName,
)
from trademind.market_data.calendar import (
    IST,
    NSE_SESSION_CLOSE,
    NSE_SESSION_OPEN,
    NSEMarketCalendar,
)
from trademind.market_data.provider import (
    INTERVAL_DURATION_MINUTES,
    MarketDataProvider,
    ProviderInstrument,
    ProviderMetadata,
    RawCandle,
    RawQuote,
    SymbolMappingRequest,
)

# Representative NSE equity universe for offline fixture testing only.
_FIXTURE_NSE_INSTRUMENTS: tuple[tuple[str, str, str, Decimal], ...] = (
    ("RELIANCE", "2885", "Reliance Industries Limited (Fixture)", Decimal("2450.00")),
    ("TCS", "11536", "Tata Consultancy Services Limited (Fixture)", Decimal("3820.00")),
    ("INFY", "1594", "Infosys Limited (Fixture)", Decimal("1560.00")),
    ("HDFCBANK", "1333", "HDFC Bank Limited (Fixture)", Decimal("1640.00")),
    ("ICICIBANK", "4963", "ICICI Bank Limited (Fixture)", Decimal("1210.00")),
    ("SBIN", "3045", "State Bank of India (Fixture)", Decimal("785.00")),
    ("NIFTYBEES", "10576", "Nippon India ETF Nifty 50 BeES (Fixture)", Decimal("255.00")),
)

_FIXTURE_BY_SYMBOL = {symbol: entry for entry in _FIXTURE_NSE_INSTRUMENTS for symbol in [entry[0]]}


def _deterministic_step(seed_key: str) -> Decimal:
    """Return a deterministic pseudo-random basis-point move in [-120, +120] bps."""
    digest = sha256(seed_key.encode("utf-8")).digest()
    raw = int.from_bytes(digest[:2], "big") % 241  # 0..240
    bps = raw - 120
    return (Decimal(bps) / Decimal("10000")).quantize(Decimal("0.0001"))


class FixtureMarketDataProvider(MarketDataProvider):
    """Offline, deterministic, read-only market-data provider for development & CI."""

    def __init__(self, *, calendar: NSEMarketCalendar | None = None) -> None:
        self._calendar = calendar or NSEMarketCalendar()

    @property
    def name(self) -> MarketDataProviderName:
        return MarketDataProviderName.FIXTURE

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(
            name=self.name,
            display_name="Deterministic Fixture Provider (Synthetic Test Data)",
            read_only=True,
            requires_credentials=False,
            configured=True,
        )

    def discover_instruments(self, *, exchange: str = "NSE") -> list[ProviderInstrument]:
        exch = exchange.strip().upper()
        if exch != "NSE":
            return []
        results: list[ProviderInstrument] = []
        for symbol, token, name, _base_price in _FIXTURE_NSE_INSTRUMENTS:
            asset_class = AssetClass.ETF if symbol.endswith("BEES") else AssetClass.EQUITY
            results.append(
                ProviderInstrument(
                    provider=self.name,
                    symbol=symbol,
                    exchange="NSE",
                    exchange_segment="NSE",
                    trading_symbol=f"{symbol}-EQ",
                    provider_token=token,
                    name=name,
                    asset_class=asset_class,
                    currency=Currency.INR,
                    lot_size=1,
                    tick_size=Decimal("0.0500"),
                    is_active=True,
                )
            )
        return results

    def _base_price_for(self, symbol: str) -> Decimal:
        entry = _FIXTURE_BY_SYMBOL.get(symbol.upper())
        if entry is not None:
            return entry[3]
        digest = sha256(symbol.upper().encode("utf-8")).digest()
        return Decimal(500 + (digest[0] * 10)).quantize(Decimal("0.01"))

    def fetch_historical_candles(
        self,
        instrument: SymbolMappingRequest,
        *,
        interval: CandleInterval,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[RawCandle]:
        start_ist = start_utc.astimezone(IST)
        end_ist = end_utc.astimezone(IST)
        if end_ist < start_ist:
            return []

        trading_days = self._calendar.trading_days_between(start_ist.date(), end_ist.date())
        prev_close = self._base_price_for(instrument.symbol)
        candles: list[RawCandle] = []

        if interval == CandleInterval.ONE_DAY:
            for day in trading_days:
                open_dt = datetime.combine(day, time(0, 0), tzinfo=IST).astimezone(UTC)
                if open_dt < start_utc.astimezone(UTC) or open_dt > end_utc.astimezone(UTC):
                    continue
                candle = self._build_candle(
                    symbol=instrument.symbol,
                    exchange=instrument.exchange,
                    interval=interval,
                    open_time_utc=open_dt,
                    prev_close=prev_close,
                    seed=f"{instrument.symbol}|{interval.value}|{day.isoformat()}",
                )
                prev_close = candle.close
                candles.append(candle)
            return candles

        step_minutes = INTERVAL_DURATION_MINUTES[interval]
        step = timedelta(minutes=step_minutes)
        for day in trading_days:
            cursor = datetime.combine(day, NSE_SESSION_OPEN, tzinfo=IST)
            session_end = datetime.combine(day, NSE_SESSION_CLOSE, tzinfo=IST)
            while cursor < session_end:
                bar_utc = cursor.astimezone(UTC)
                if start_utc.astimezone(UTC) <= bar_utc <= end_utc.astimezone(UTC):
                    candle = self._build_candle(
                        symbol=instrument.symbol,
                        exchange=instrument.exchange,
                        interval=interval,
                        open_time_utc=bar_utc,
                        prev_close=prev_close,
                        seed=f"{instrument.symbol}|{interval.value}|{cursor.isoformat()}",
                    )
                    prev_close = candle.close
                    candles.append(candle)
                cursor += step
        return candles

    def _build_candle(
        self,
        *,
        symbol: str,
        exchange: str,
        interval: CandleInterval,
        open_time_utc: datetime,
        prev_close: Decimal,
        seed: str,
    ) -> RawCandle:
        open_p = (prev_close * (Decimal("1") + _deterministic_step(f"{seed}:o") / 4)).quantize(
            Decimal("0.05"),
            rounding=ROUND_HALF_EVEN,
        )
        close_p = (open_p * (Decimal("1") + _deterministic_step(f"{seed}:c"))).quantize(
            Decimal("0.05"),
            rounding=ROUND_HALF_EVEN,
        )
        wick_up = abs(_deterministic_step(f"{seed}:h"))
        wick_dn = abs(_deterministic_step(f"{seed}:l"))
        high_p = (max(open_p, close_p) * (Decimal("1") + wick_up)).quantize(
            Decimal("0.05"),
            rounding=ROUND_HALF_EVEN,
        )
        low_p = (min(open_p, close_p) * (Decimal("1") - wick_dn)).quantize(
            Decimal("0.05"),
            rounding=ROUND_HALF_EVEN,
        )
        # Ensure strictly valid OHLC bounds after rounding to tick size.
        open_p = max(open_p, Decimal("0.05"))
        close_p = max(close_p, Decimal("0.05"))
        low_p = max(Decimal("0.05"), min(low_p, open_p, close_p))
        high_p = max(high_p, open_p, close_p)

        digest = sha256(f"{seed}:v".encode()).digest()
        volume = 50_000 + (int.from_bytes(digest[:3], "big") % 500_000)

        return RawCandle(
            symbol=symbol.upper(),
            exchange=exchange.upper(),
            interval=interval,
            open_time=open_time_utc,
            open=open_p,
            high=high_p,
            low=low_p,
            close=close_p,
            volume=volume,
            provider=self.name,
        )

    def fetch_quotes(
        self,
        instruments: list[SymbolMappingRequest],
    ) -> tuple[list[RawQuote], list[str]]:
        now_utc = datetime.now(UTC)
        session = self._calendar.session_status(now_utc)
        if session.is_market_open:
            source_ts = now_utc - timedelta(seconds=5)
        else:
            last_bounds = self._calendar.session_bounds_utc(session.last_trading_day)
            source_ts = last_bounds[1] if last_bounds else now_utc

        quotes: list[RawQuote] = []
        unfetched: list[str] = []
        for item in instruments:
            if item.exchange.upper() != "NSE":
                unfetched.append(item.symbol.upper())
                continue
            prev_close = self._base_price_for(item.symbol)
            day_seed = f"{item.symbol}|{session.last_trading_day.isoformat()}"
            candle = self._build_candle(
                symbol=item.symbol,
                exchange=item.exchange,
                interval=CandleInterval.ONE_DAY,
                open_time_utc=source_ts,
                prev_close=prev_close,
                seed=day_seed,
            )
            net_change = (candle.close - prev_close).quantize(Decimal("0.01"))
            pct_change = (
                ((net_change / prev_close) * Decimal("100")).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_EVEN,
                )
                if prev_close > 0
                else Decimal("0.00")
            )
            quotes.append(
                RawQuote(
                    symbol=item.symbol.upper(),
                    exchange=item.exchange.upper(),
                    provider=self.name,
                    ltp=candle.close,
                    open=candle.open,
                    high=candle.high,
                    low=candle.low,
                    close=prev_close,
                    volume=candle.volume,
                    net_change=net_change,
                    percent_change=pct_change,
                    source_timestamp=source_ts,
                    fetched_at=now_utc,
                )
            )
        return quotes, unfetched
