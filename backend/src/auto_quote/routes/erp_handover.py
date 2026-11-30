from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.erp_handover import ErpHandoverController
from auto_quote.models.erp_handover import HandoverCheck, HandoverRequest
from auto_quote.models.quote_draft import QuoteDraft
from auto_quote.routes.paths import ApiPaths


def create_erp_handover_router(erp_handover_controller: ErpHandoverController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    @router.get(ApiPaths.ERP_HANDOVER_CHECK)
    async def check_handover(extraction_id: str, user: CurrentUser) -> HandoverCheck:
        return await erp_handover_controller.check(extraction_id)

    @router.post(ApiPaths.ERP_HANDOVER)
    async def hand_over(extraction_id: str, request: HandoverRequest, user: CurrentUser) -> QuoteDraft:
        return await erp_handover_controller.hand_over(extraction_id, request)

    return router
