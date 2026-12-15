from collections.abc import Callable, Iterable
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from pathlib import Path

from loguru import logger

from auto_quote.models.usage import (
    ModelPrice,
    UsageBucket,
    UsageEntry,
    UsageModelTotals,
    UsageOverview,
    UsagePeriod,
    UsagePrices,
    UsageTotals,
)


TOKENS_PER_PRICE_UNIT = 1_000_000
BUCKET_COUNTS = {UsagePeriod.DAY: 31, UsagePeriod.WEEK: 13, UsagePeriod.MONTH: 12}


class UsageScope:
    """The calls of one API request. The run id comes from the path, or is set once a new run has its id."""

    def __init__(self, extraction_id: str | None):
        self.extraction_id = extraction_id
        self.entries: list[UsageEntry] = []
        # True once the request has ended: work it started in the background (building the document index) records its calls directly.
        self.is_closed = False


_current_scope: ContextVar[UsageScope | None] = ContextVar("usage_scope", default=None)


def start_scope(extraction_id: str | None) -> UsageScope:
    scope = UsageScope(extraction_id)
    _current_scope.set(scope)
    return scope


# A new run gets its id only when it is stored; the calls made while building it belong to it.
def assign_run(extraction_id: str) -> None:
    scope = _current_scope.get()
    if scope is not None and scope.extraction_id is None:
        scope.extraction_id = extraction_id


class UsageTracker:
    """Counts the tokens of every model call per quote run in a local file and prices them with the list prices set in the admin.

    Costs are worked out when read, so a corrected price applies to earlier calls too.
    """

    def __init__(self, usage_file: Path, prices_file: Path, usd_rate: Callable[[], float | None] | None = None):
        self.usage_file = usage_file
        self.prices_file = prices_file
        self.usd_rate = usd_rate or (lambda: None)

    # Called after every model call; recording never makes the call itself fail.
    def record(self, model: str, input_tokens: int, cached_input_tokens: int = 0, output_tokens: int = 0) -> None:
        try:
            entry = UsageEntry(
                time=datetime.now().astimezone(),
                model=model,
                input_tokens=input_tokens,
                cached_input_tokens=cached_input_tokens,
                output_tokens=output_tokens,
            )
            scope = _current_scope.get()
            if scope is not None and not scope.is_closed:
                scope.entries.append(entry)
            else:
                self._append([entry.model_copy(update={"extraction_id": scope.extraction_id if scope is not None else None})])
        except Exception as error:
            logger.warning(f"Model usage not recorded: {error}")

    # Before a request is answered and at its end, the calls are written with the run they belong to. Returns how many were written.
    def flush(self, scope: UsageScope) -> int:
        if not scope.entries:
            return 0
        count = len(scope.entries)
        try:
            self._append([entry.model_copy(update={"extraction_id": scope.extraction_id}) for entry in scope.entries])
        except OSError as error:
            logger.warning(f"Model usage not written: {error}")
        scope.entries = []
        return count

    def get_prices(self) -> UsagePrices:
        if not self.prices_file.is_file():
            return UsagePrices()
        try:
            return UsagePrices.model_validate_json(self.prices_file.read_text(encoding="utf-8"))
        except ValueError as error:
            logger.warning(f"Prices {self.prices_file.name} not read: {error}")
            return UsagePrices()

    # Models already used appear with an empty price so the admin can fill it in.
    def get_prices_with_used_models(self) -> UsagePrices:
        prices = self.get_prices()
        models = dict(prices.models)
        for entry in self._read():
            models.setdefault(entry.model, ModelPrice())
        return UsagePrices(models=dict(sorted(models.items())))

    def set_prices(self, prices: UsagePrices) -> UsagePrices:
        self.prices_file.parent.mkdir(parents=True, exist_ok=True)
        self.prices_file.write_text(prices.model_dump_json(indent=2), encoding="utf-8")
        return prices

    def get_run_totals(self, extraction_id: str) -> UsageTotals:
        entries = [entry for entry in self._read() if entry.extraction_id == extraction_id]
        return self._totals(entries, self.get_prices(), self.usd_rate())

    def get_overview(self, period: UsagePeriod, today: date | None = None) -> UsageOverview:
        today = today or datetime.now().astimezone().date()
        entries = self._read()
        prices = self.get_prices()
        rate = self.usd_rate()

        def since(start: date) -> UsageTotals:
            return self._totals((entry for entry in entries if _local_date(entry) >= start), prices, rate)

        # The history starts with the first counted day (Tim, 14.12.2026): no empty periods from before the tracking.
        first_day = min((_local_date(entry) for entry in entries), default=today)
        starts = _bucket_starts(period, today, first_day)
        grouped: dict[date, list[UsageEntry]] = {start: [] for start in starts}
        for entry in entries:
            start = _period_start(period, _local_date(entry))
            if start in grouped:
                grouped[start].append(entry)
        buckets = [UsageBucket(start=start, **self._totals(grouped[start], prices, rate).model_dump()) for start in starts]

        models = sorted({entry.model for entry in entries})
        by_model = [
            UsageModelTotals(model=model, **self._totals((entry for entry in entries if entry.model == model), prices, rate).model_dump())
            for model in models
        ]
        return UsageOverview(
            period=period,
            today=since(today),
            this_week=since(_period_start(UsagePeriod.WEEK, today)),
            this_month=since(_period_start(UsagePeriod.MONTH, today)),
            buckets=buckets,
            by_model=by_model,
            usd_rate=rate,
        )

    def _totals(self, entries: Iterable[UsageEntry], prices: UsagePrices, rate: float | None) -> UsageTotals:
        totals = UsageTotals()
        runs: set[str] = set()
        missing: set[str] = set()
        for entry in entries:
            totals.calls += 1
            totals.input_tokens += entry.input_tokens
            totals.cached_input_tokens += entry.cached_input_tokens
            totals.output_tokens += entry.output_tokens
            if entry.extraction_id is not None:
                runs.add(entry.extraction_id)
            price = prices.models.get(entry.model)
            if price is None or (price.input == 0 and price.output == 0):
                missing.add(entry.model)
                continue
            totals.cost_usd += _cost(entry, price)
        totals.runs = len(runs)
        totals.models_without_price = sorted(missing)
        totals.cost_chf = totals.cost_usd * rate if rate else None
        return totals

    def _append(self, entries: list[UsageEntry]) -> None:
        self.usage_file.parent.mkdir(parents=True, exist_ok=True)
        with self.usage_file.open("a", encoding="utf-8") as file:
            for entry in entries:
                file.write(entry.model_dump_json() + "\n")

    def _read(self) -> list[UsageEntry]:
        if not self.usage_file.is_file():
            return []
        entries = []
        for line in self.usage_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entries.append(UsageEntry.model_validate_json(line))
            except ValueError:
                logger.warning(f"Unreadable line in {self.usage_file.name} skipped")
        return entries


def _cost(entry: UsageEntry, price: ModelPrice) -> float:
    is_long = price.long_context_from_tokens is not None and entry.input_tokens >= price.long_context_from_tokens
    input_price = price.long_context_input if is_long and price.long_context_input is not None else price.input
    output_price = price.long_context_output if is_long and price.long_context_output is not None else price.output
    cached_price = price.long_context_cached_input if is_long and price.long_context_cached_input is not None else price.cached_input
    cached_tokens = min(entry.cached_input_tokens, entry.input_tokens) if cached_price is not None else 0
    return (
        (entry.input_tokens - cached_tokens) * input_price + cached_tokens * (cached_price or 0.0) + entry.output_tokens * output_price
    ) / TOKENS_PER_PRICE_UNIT


def _local_date(entry: UsageEntry) -> date:
    return entry.time.astimezone().date()


# Weeks start on Monday, months on the first.
def _period_start(period: UsagePeriod, day: date) -> date:
    if period == UsagePeriod.WEEK:
        return day - timedelta(days=day.weekday())
    if period == UsagePeriod.MONTH:
        return day.replace(day=1)
    return day


def _bucket_starts(period: UsagePeriod, today: date, first_day: date) -> list[date]:
    starts = [_period_start(period, today)]
    first_start = _period_start(period, first_day)
    while len(starts) < BUCKET_COUNTS[period] and starts[-1] > first_start:
        previous = starts[-1] - timedelta(days=1)
        starts.append(_period_start(period, previous))
    return starts
