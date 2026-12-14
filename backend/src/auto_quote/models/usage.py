from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel


class UsageEntry(BaseModel):
    """One call to the model provider: when, for which quote run, which model and how many tokens."""

    time: datetime
    # The run the call belongs to; None for calls outside a run (e.g. building the document index).
    extraction_id: str | None = None
    model: str
    input_tokens: int = 0
    # Part of input_tokens the provider read from its cache, billed at the cached price.
    cached_input_tokens: int = 0
    output_tokens: int = 0


class ModelPrice(BaseModel):
    """List price of a model in USD per million tokens, as the provider publishes it."""

    input: float = 0.0
    cached_input: float | None = None
    output: float = 0.0
    # From this many input tokens per call the long-context prices apply (None: one price for every call).
    long_context_from_tokens: int | None = None
    long_context_input: float | None = None
    long_context_cached_input: float | None = None
    long_context_output: float | None = None


class UsagePrices(BaseModel):
    # Keyed by model name as the provider reports it.
    models: dict[str, ModelPrice] = {}


class UsageTotals(BaseModel):
    calls: int = 0
    runs: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    # None when no USD rate is set.
    cost_chf: float | None = None
    # Models used without a price: their calls count as 0.
    models_without_price: list[str] = []


class UsagePeriod(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"


class UsageBucket(UsageTotals):
    start: date


class UsageModelTotals(UsageTotals):
    model: str


class UsageOverview(BaseModel):
    period: UsagePeriod
    today: UsageTotals
    this_week: UsageTotals
    this_month: UsageTotals
    # Newest first, from the first counted day on; periods without calls in between are included so gaps are visible.
    buckets: list[UsageBucket]
    by_model: list[UsageModelTotals]
    usd_rate: float | None = None
