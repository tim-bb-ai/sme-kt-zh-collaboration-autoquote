from typing import Annotated

from fastapi import APIRouter, Depends, Query

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.errors import NotFoundError
from auto_quote.onlineshop.models import ExchangeRates, ShopImportResult
from auto_quote.onlineshop.search import ShopArticleOptions, ShopSearchResult
from auto_quote.routes.paths import ApiPaths


ONLINESHOP_IMPORT = f"{ApiPaths.API}/onlineshop/import"
ONLINESHOP_SEARCH = f"{ApiPaths.API}/onlineshop/search"
ONLINESHOP_SIMILAR = f"{ApiPaths.API}/onlineshop/articles/{{product_reference}}/similar"
ONLINESHOP_ARTICLE_OPTIONS = f"{ApiPaths.API}/onlineshop/articles/{{product_reference}}/options"
EXCHANGE_RATES = f"{ApiPaths.API}/exchange-rates"
MAX_RESULTS = 50


def create_onlineshop_router(onlineshop_controller: OnlineshopController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    # Reads the newest online shop export and brings the product catalogue up to date with it (takes about a minute).
    @router.post(ONLINESHOP_IMPORT)
    async def import_onlineshop(user: CurrentUser) -> ShopImportResult:
        return await onlineshop_controller.import_shop()

    # The exchange rates of bb's CFO (CHF per unit), editable in the admin.
    @router.get(EXCHANGE_RATES)
    async def get_exchange_rates(user: CurrentUser) -> ExchangeRates:
        return ExchangeRates(rates=onlineshop_controller.get_config().exchange_rates)

    @router.put(EXCHANGE_RATES)
    async def set_exchange_rates(rates: ExchangeRates, user: CurrentUser) -> ExchangeRates:
        return onlineshop_controller.set_exchange_rates(rates)

    # Shop articles matching the words or the article number, with the shop price for the quantity.
    @router.get(ONLINESHOP_SEARCH)
    async def search_onlineshop(
        user: CurrentUser,
        q: Annotated[str, Query(min_length=1)],
        quantity: Annotated[float, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_RESULTS)] = 10,
    ) -> list[ShopSearchResult]:
        return await onlineshop_controller.search(q, quantity, limit)

    # Articles of the same type in the same price class, as alternatives.
    @router.get(ONLINESHOP_SIMILAR)
    async def similar_articles(
        product_reference: str,
        user: CurrentUser,
        quantity: Annotated[float, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_RESULTS)] = 3,
    ) -> list[ShopSearchResult]:
        return await onlineshop_controller.similar(product_reference, quantity, limit)

    # Colours and finishings of a shop article, for the position card.
    @router.get(ONLINESHOP_ARTICLE_OPTIONS)
    async def article_options(product_reference: str, user: CurrentUser) -> ShopArticleOptions:
        options = onlineshop_controller.article_options(product_reference.strip())
        if options is None:
            raise NotFoundError("Shop article", product_reference)
        return options

    return router
