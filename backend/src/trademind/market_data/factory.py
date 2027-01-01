"""Factory constructing the configured MarketDataProvider from validated Settings."""

from trademind.core.config import Settings
from trademind.domain.enums import MarketDataProviderName
from trademind.market_data.angel_one import AngelOneSmartAPIProvider
from trademind.market_data.calendar import NSEMarketCalendar
from trademind.market_data.fixtures import FixtureMarketDataProvider
from trademind.market_data.provider import MarketDataProvider
from trademind.market_data.resilience import RetryPolicy


def build_nse_calendar(settings: Settings) -> NSEMarketCalendar:
    """Create the NSE market calendar with optional external holiday overrides."""
    return NSEMarketCalendar(holidays_file=settings.NSE_HOLIDAYS_FILE)


def build_market_data_provider(
    settings: Settings,
    *,
    calendar: NSEMarketCalendar | None = None,
) -> MarketDataProvider:
    """Construct the active read-only market-data provider from Settings."""
    resolved_calendar = calendar or build_nse_calendar(settings)
    if settings.MARKET_DATA_PROVIDER == MarketDataProviderName.FIXTURE:
        return FixtureMarketDataProvider(calendar=resolved_calendar)

    if settings.MARKET_DATA_PROVIDER == MarketDataProviderName.ANGEL_ONE:
        assert settings.ANGELONE_API_KEY is not None
        assert settings.ANGELONE_CLIENT_CODE is not None
        assert settings.ANGELONE_PIN is not None
        assert settings.ANGELONE_TOTP_SECRET is not None
        retry_policy = RetryPolicy(
            max_retries=settings.MARKET_DATA_MAX_RETRIES,
            base_delay_seconds=settings.MARKET_DATA_RETRY_BASE_SECONDS,
            max_delay_seconds=settings.MARKET_DATA_RETRY_MAX_SECONDS,
        )
        return AngelOneSmartAPIProvider(
            api_key=settings.ANGELONE_API_KEY.get_secret_value(),
            client_code=settings.ANGELONE_CLIENT_CODE,
            pin=settings.ANGELONE_PIN.get_secret_value(),
            totp_secret=settings.ANGELONE_TOTP_SECRET.get_secret_value(),
            base_url=settings.ANGELONE_BASE_URL,
            scrip_master_url=settings.ANGELONE_SCRIP_MASTER_URL,
            client_local_ip=settings.ANGELONE_CLIENT_LOCAL_IP,
            client_public_ip=settings.ANGELONE_CLIENT_PUBLIC_IP,
            mac_address=settings.ANGELONE_MAC_ADDRESS,
            timeout_seconds=settings.MARKET_DATA_REQUEST_TIMEOUT_SECONDS,
            historical_rps=settings.ANGELONE_HISTORICAL_RPS,
            quote_rps=settings.ANGELONE_QUOTE_RPS,
            max_quote_batch_size=settings.ANGELONE_MAX_QUOTE_BATCH_SIZE,
            retry_policy=retry_policy,
        )

    raise ValueError(f"Unsupported market-data provider: {settings.MARKET_DATA_PROVIDER}")
