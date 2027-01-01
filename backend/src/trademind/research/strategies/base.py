"""Base contracts for configurable, versioned, research-only strategies."""

import hashlib
import json
from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from trademind.domain.enums import CandleInterval
from trademind.research.models import (
    CompletedCandleBar,
    SignalCandidate,
    StrategyMetadata,
)


def compute_config_hash(strategy_id: str, version: str, params: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hash over strategy ID, version, and sorted params."""
    canonical = json.dumps(
        {"strategy_id": strategy_id, "version": version, "params": params},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def compute_signal_expiry(
    candle_close_time: datetime,
    *,
    ttl_minutes: int,
) -> datetime:
    """Anchor signal expiration deterministically to the completed candle close_time."""
    base = (
        candle_close_time.replace(tzinfo=UTC)
        if candle_close_time.tzinfo is None
        else candle_close_time.astimezone(UTC)
    )
    return base + timedelta(minutes=ttl_minutes)


class StrategyParams(BaseModel):
    """Base validated configuration model shared by all versioned strategies."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    signal_ttl_minutes: int = Field(default=1440, ge=5, le=43200)


class ResearchStrategy(ABC):
    """Interface for deterministic, versioned, experimental research strategies.

    Strategies ONLY emit BUY/SELL/HOLD candidates — they have zero access to orders,
    brokers, or execution services.
    """

    @property
    @abstractmethod
    def strategy_id(self) -> str:
        """Stable machine identifier (e.g. `trend_following_ema_macd`)."""

    @property
    @abstractmethod
    def version(self) -> str:
        """Semantic version string (e.g. `1.0.0`)."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable strategy name."""

    @property
    @abstractmethod
    def description(self) -> str:
        """Concise description of experimental baseline rules."""

    @abstractmethod
    def default_params(self) -> StrategyParams:
        """Return default validated parameter object."""

    @abstractmethod
    def parse_params(self, raw_params: dict[str, Any] | None) -> StrategyParams:
        """Validate and return typed strategy parameters."""

    def get_metadata(self) -> StrategyMetadata:
        defaults = self.default_params().model_dump(mode="json")
        return StrategyMetadata(
            strategy_id=self.strategy_id,
            version=self.version,
            name=self.name,
            description=self.description,
            is_experimental=True,
            default_params=defaults,
            config_hash=compute_config_hash(self.strategy_id, self.version, defaults),
        )

    @abstractmethod
    def evaluate(
        self,
        *,
        symbol: str,
        exchange: str,
        interval: CandleInterval,
        candles: Sequence[CompletedCandleBar],
        as_of_utc: datetime,
        params: StrategyParams | None = None,
        benchmark_candles: Sequence[CompletedCandleBar] | None = None,
        benchmark_symbol: str = "NIFTYBEES",
    ) -> SignalCandidate:
        """Evaluate strictly on completed candles (`close_time <= as_of_utc`)."""


class StrategyRegistry:
    """In-memory registry mapping `strategy_id` -> versioned `ResearchStrategy`."""

    def __init__(self, strategies: Sequence[ResearchStrategy] = ()) -> None:
        self._strategies: dict[str, ResearchStrategy] = {}
        for strategy in strategies:
            self.register(strategy)

    def register(self, strategy: ResearchStrategy) -> None:
        self._strategies[strategy.strategy_id] = strategy

    def get(self, strategy_id: str) -> ResearchStrategy | None:
        return self._strategies.get(strategy_id)

    def list_all(self) -> list[ResearchStrategy]:
        return [self._strategies[k] for k in sorted(self._strategies)]

    def list_metadata(self) -> list[StrategyMetadata]:
        return [s.get_metadata() for s in self.list_all()]
