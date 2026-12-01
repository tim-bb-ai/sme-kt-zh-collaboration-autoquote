from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.price_list import PriceListController
from auto_quote.models.product import Product
from auto_quote.onlineshop.search import ShopSearchResult
from auto_quote.price_lists.models import PriceListImportResult
from auto_quote.routes.paths import ApiPaths


PRICE_LISTS_IMPORT = f"{ApiPaths.API}/price-lists/import"
PRICE_LISTS_SEARCH = f"{ApiPaths.API}/price-lists/search"
MAX_RESULTS = 50


def create_price_list_router(
    price_list_controller: PriceListController,
    auth_provider: AuthProvider,
    # Articles the online shop prices (same supplier article), left out of the search.
    covered_by_shop: Callable[[Product], bool] | None = None,
) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    # Reads all supplier price lists again and brings the product catalogue up to date with them.
    @router.post(PRICE_LISTS_IMPORT)
    async def import_price_lists(user: CurrentUser) -> PriceListImportResult:
        return await price_list_controller.import_price_lists()

    # Price list articles matching the words or the article number, with the price for the quantity.
    @router.get(PRICE_LISTS_SEARCH)
    async def search_price_lists(
        user: CurrentUser,
        q: Annotated[str, Query(min_length=1)],
        quantity: Annotated[float, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_RESULTS)] = 10,
    ) -> list[ShopSearchResult]:
        return await price_list_controller.search(q, quantity, limit, exclude=covered_by_shop)

    return router
