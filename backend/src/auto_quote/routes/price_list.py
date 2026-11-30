from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.price_list import PriceListController
from auto_quote.price_lists.models import PriceListImportResult
from auto_quote.routes.paths import ApiPaths


PRICE_LISTS_IMPORT = f"{ApiPaths.API}/price-lists/import"


def create_price_list_router(price_list_controller: PriceListController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    # Reads all supplier price lists again and brings the product catalogue up to date with them.
    @router.post(PRICE_LISTS_IMPORT)
    async def import_price_lists(user: CurrentUser) -> PriceListImportResult:
        return await price_list_controller.import_price_lists()

    return router
