import re
from typing import Annotated

from fastapi import APIRouter, Depends
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.usage import UsageTracker, start_scope
from auto_quote.models.usage import UsageOverview, UsagePeriod, UsagePrices, UsageTotals
from auto_quote.routes.paths import ApiPaths


USAGE = f"{ApiPaths.API}/usage"
USAGE_PRICES = f"{USAGE}/prices"
USAGE_RUN = f"{USAGE}/extractions/{{extraction_id}}"
RUN_PATH = re.compile(rf"^{re.escape(ApiPaths.EXTRACTIONS)}/([^/]+)")
NEW_RUN_SEGMENTS = {"from-mail"}
# On every answer the model was used for: the number of calls. The view reads the costs of the run again when it sees it.
MODEL_CALLS_HEADER = "X-Model-Calls"


def create_usage_router(usage_tracker: UsageTracker, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    @router.get(USAGE)
    async def get_overview(user: CurrentUser, period: UsagePeriod = UsagePeriod.DAY) -> UsageOverview:
        return usage_tracker.get_overview(period)

    @router.get(USAGE_RUN)
    async def get_run_totals(extraction_id: str, user: CurrentUser) -> UsageTotals:
        return usage_tracker.get_run_totals(extraction_id)

    @router.get(USAGE_PRICES)
    async def get_prices(user: CurrentUser) -> UsagePrices:
        return usage_tracker.get_prices_with_used_models()

    @router.put(USAGE_PRICES)
    async def set_prices(prices: UsagePrices, user: CurrentUser) -> UsagePrices:
        return usage_tracker.set_prices(prices)

    return router


class UsageScopeMiddleware:
    """Collects the model calls of each request and writes them with the run of its path (/extractions/{id}/…).

    They are written before the answer goes out, so the costs the view reads next already contain them, whatever the request was for.
    """

    def __init__(self, app: ASGIApp, usage_tracker: UsageTracker):
        self.app = app
        self.usage_tracker = usage_tracker

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        match = RUN_PATH.match(scope.get("path", ""))
        extraction_id = match.group(1) if match is not None and match.group(1) not in NEW_RUN_SEGMENTS else None
        usage_scope = start_scope(extraction_id)

        async def send_with_usage(message: Message) -> None:
            if message["type"] == "http.response.start":
                count = self.usage_tracker.flush(usage_scope)
                if count:
                    MutableHeaders(scope=message)[MODEL_CALLS_HEADER] = str(count)
            await send(message)

        try:
            await self.app(scope, receive, send_with_usage)
        finally:
            self.usage_tracker.flush(usage_scope)
            usage_scope.is_closed = True
