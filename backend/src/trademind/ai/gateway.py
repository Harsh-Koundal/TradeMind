"""Provider isolation, bounded caching and durable paid-call admission."""

import asyncio
import hashlib
import json
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from decimal import ROUND_CEILING
from typing import NoReturn

from pydantic import SecretStr
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from trademind.ai.contracts import PROMPT_VERSION, Assessment, Snapshot
from trademind.ai.providers import (
    MAX_INPUT_BYTES,
    MAX_OUTPUT_TOKENS,
    AIProvider,
    MockProvider,
    OllamaProvider,
    OpenAIProvider,
)
from trademind.core.config import Settings
from trademind.db.base import utc_now
from trademind.db.models import AIUsageRecord


def build_provider(settings: Settings) -> AIProvider:
    if settings.AI_PROVIDER == "openai":
        return OpenAIProvider(
            settings.AI_MODEL, settings.AI_TIMEOUT_SECONDS, settings.OPENAI_API_KEY or SecretStr("")
        )
    if settings.AI_PROVIDER == "ollama":
        return OllamaProvider(settings.AI_MODEL, settings.AI_TIMEOUT_SECONDS)
    return MockProvider()


def reserve_cost(db: Session, settings: Settings, now: datetime) -> bool:
    # Upper estimate reserves one token per payload byte plus schema/framing margin.
    tokens = MAX_INPUT_BYTES + 4096 + MAX_OUTPUT_TOKENS
    micros = int(
        (settings.AI_MAX_USD_PER_MILLION_TOKENS * tokens).to_integral_value(rounding=ROUND_CEILING)
    )
    cap = int(settings.AI_DAILY_BUDGET_USD * 1000000)
    if not 0 < micros <= cap:
        return False
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    usage = AIUsageRecord
    with db.begin():
        stmt = insert(usage).values(day=now.date().isoformat(), reserved_micros=micros)
        updated = stmt.on_conflict_do_update(
            index_elements=["day"],
            set_={"reserved_micros": usage.reserved_micros + micros},
            where=usage.reserved_micros <= cap - micros,
        ).returning(usage.day)
        return db.scalar(updated) is not None


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Ambiguous response.")
    return obj


def _reject_constant(value: str) -> NoReturn:
    raise ValueError("Non-finite number.")


def validate_response(raw: str, snapshot: Snapshot) -> Assessment:
    if not isinstance(raw, str) or len(raw.encode()) > 16384:
        raise ValueError("Invalid response length.")
    parsed = json.loads(raw, object_pairs_hook=_unique, parse_constant=_reject_constant)
    if (
        not isinstance(parsed, dict)
        or not isinstance(parsed.get("expires_at"), str)
        or "T" not in parsed["expires_at"]
    ):
        raise ValueError("Expected an ISO timestamp.")
    result = Assessment.model_validate_json(raw, strict=True)
    ids = set(result.evidence_ids)
    if (
        len(ids) != len(result.evidence_ids)
        or not ids <= snapshot.evidence_ids()
        or (result.action != "HOLD" and "technical" not in ids)
        or not utc_now() < result.expires_at <= snapshot.as_of + timedelta(minutes=15)
    ):
        raise ValueError("Invalid evidence or expiration.")
    return result


class Gateway:
    def __init__(self, provider: AIProvider) -> None:
        self.provider = provider
        self.cache: OrderedDict[bytes, tuple[float, Assessment]] = OrderedDict()
        self.lock = threading.Lock()

    async def _invoke(self, snapshot: Snapshot, timeout: float) -> str:
        async with asyncio.timeout(timeout):
            return await self.provider.complete(snapshot)

    def assess(
        self, db: Session, settings: Settings, snapshot: Snapshot
    ) -> tuple[Assessment | None, bool, str]:
        # Exclude collection time only. All source timestamps and data remain keyed.
        data = snapshot.model_dump(mode="json", exclude={"as_of": True, "technical": {"as_of_utc"}})
        key = hashlib.sha256(
            json.dumps(
                [self.provider.name, self.provider.model, PROMPT_VERSION, data], sort_keys=True
            ).encode()
        ).digest()
        if not self.lock.acquire(timeout=settings.AI_TIMEOUT_SECONDS):
            return None, False, "PROVIDER_BUSY"
        try:
            cached = self.cache.get(key)
            if cached and cached[0] > time.monotonic() and cached[1].expires_at > utc_now():
                self.cache.move_to_end(key)
                return cached[1], True, "OK"
            if isinstance(self.provider, OpenAIProvider) and not self.provider.configured:
                return None, False, "PROVIDER_NOT_CONFIGURED"
            if self.provider.name == "openai" and not reserve_cost(db, settings, utc_now()):
                return None, False, "BUDGET_LIMIT"
            try:
                raw = asyncio.run(self._invoke(snapshot, settings.AI_TIMEOUT_SECONDS))
                result = validate_response(raw, snapshot)
            except Exception:
                # External error payloads can contain credentials or untrusted text.
                return None, False, "INVALID_OR_UNAVAILABLE"
            if settings.AI_CACHE_SECONDS:
                self.cache[key] = (time.monotonic() + settings.AI_CACHE_SECONDS, result)
                self.cache.move_to_end(key)
                if len(self.cache) > 128:
                    self.cache.popitem(last=False)
            return result, False, "OK"
        finally:
            self.lock.release()
