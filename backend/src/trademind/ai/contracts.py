"""Only these research fields may cross the model boundary."""

import re
import unicodedata
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from trademind.domain.enums import CandleInterval
from trademind.domain.money import Quantity
from trademind.research.models import IndicatorSnapshot

ProviderName = Literal["mock", "ollama", "openai"]
Action = Literal["BUY", "SELL", "HOLD"]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")]
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9&_.-]{1,32}$")]
Text = Annotated[str, Field(min_length=1, max_length=400)]
PROMPT_VERSION = "research-v1"
POLICY_VERSION = "agreement-v1"


def safe_text(value: str) -> str:
    clean = unicodedata.normalize("NFKC", value).strip()
    if (
        not clean
        or any(unicodedata.category(c).startswith("C") for c in clean)
        or re.search(
            r"ignore.{0,50}(instructions?|previous|above)|system\s*(prompt|:)|"
            r"developer\s*:|<[/!a-z]|\[INST\]|\b(tool.call|execute|override|jailbreak|credentials?"
            r"|password|api.key|secret|bearer|place.order)\b|https?://|sk-[\w-]{10,}",
            clean,
            re.I,
        )
    ):
        raise ValueError("Unsafe research text.")
    return clean


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: Symbol
    exchange: Symbol = "NSE"
    interval: CandleInterval = CandleInterval.ONE_DAY
    strategy_id: Identifier = "trend_following_ema_macd"
    quantity: Quantity = Field(gt=0)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: Identifier
    source: Identifier
    published_at: AwareDatetime
    text: Text

    @field_validator("text")
    @classmethod
    def sanitize(cls, value: str) -> str:
        return safe_text(value)


class Publication(Evidence):
    symbol: Symbol
    exchange: Symbol
    kind: Literal["fundamental", "news", "disclosure"]
    allowed_providers: list[ProviderName] = Field(max_length=3)


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    as_of: datetime
    market_data_provider: Literal["fixture", "angel_one"]
    technical_id: Literal["technical"] = "technical"
    technical: IndicatorSnapshot
    fundamentals: list[Evidence]
    news: list[Evidence]
    disclosures: list[Evidence]

    def evidence_ids(self) -> set[str]:
        return {
            "technical",
            *(item.id for item in self.fundamentals + self.news + self.disclosures),
        }


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)
    action: Action
    reasons: list[Text] = Field(min_length=1, max_length=5)
    evidence_ids: list[Identifier] = Field(min_length=1, max_length=10)
    uncertainty: float = Field(ge=0, le=1)
    expires_at: AwareDatetime

    @field_validator("reasons")
    @classmethod
    def sanitize(cls, values: list[str]) -> list[str]:
        return [safe_text(value) for value in values]


class Decision(BaseModel):
    action: Action = "HOLD"
    reason: str
    provider: ProviderName
    model: str
    prompt_version: str = PROMPT_VERSION
    policy_version: str = POLICY_VERSION
    strategy_id: str
    strategy_version: str
    quantity: Quantity
    strategy_action: Action
    strategy_config_hash: str
    snapshot: Snapshot
    assessment: Assessment | None = None
    expires_at: datetime | None = None
    cached: bool = False
    risk_status: Literal["NOT_EVALUATED", "PASSED", "REJECTED"] = "NOT_EVALUATED"
    order_execution_enabled: Literal[False] = False
