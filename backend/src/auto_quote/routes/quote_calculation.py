from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.quote_calculation import QuoteCalculationController
from auto_quote.models.quote_calculation import QuoteCalculation
from auto_quote.routes.paths import ApiPaths


EXTRACTION_QUOTE_CALCULATION = f"{ApiPaths.EXTRACTION}/quote-calculation"


def create_quote_calculation_router(quote_calculation_controller: QuoteCalculationController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    @router.get(EXTRACTION_QUOTE_CALCULATION)
    async def get_quote_calculation(extraction_id: str, user: CurrentUser) -> QuoteCalculation:
        return await quote_calculation_controller.get_quote_calculation(extraction_id)

    return router
