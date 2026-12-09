from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.quote_draft import QuoteDraftController
from auto_quote.models.quote_draft import (
    DraftInstruction,
    DraftPositionInput,
    DraftPositionOrder,
    DraftPositionUpdate,
    ErpHeaderOptions,
    InstructionResult,
    PkonfigArticles,
    PositionConfiguration,
    PositionConfigurationRequest,
    QuoteDraft,
    QuoteDraftUpdate,
    ReviewItemUpdate,
)
from auto_quote.routes.paths import ApiPaths


def create_quote_draft_router(quote_draft_controller: QuoteDraftController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    # The choices of the enventa header fields (Liefertext, Zahlung, VK, ABW).
    @router.get(ApiPaths.QUOTE_HEADER_OPTIONS)
    async def get_header_options(user: CurrentUser) -> ErpHeaderOptions:
        return quote_draft_controller.get_header_options()

    # The cost articles that can be added as rows in the P-Konfig (transport, customs, other costs ...).
    @router.get(ApiPaths.PKONFIG_ARTICLES)
    async def get_pkonfig_articles(user: CurrentUser) -> PkonfigArticles:
        return quote_draft_controller.get_pkonfig_articles()

    @router.get(ApiPaths.QUOTE_DRAFT)
    async def get_draft(extraction_id: str, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.get_draft(extraction_id)

    @router.patch(ApiPaths.QUOTE_DRAFT)
    async def update_draft(extraction_id: str, draft_update: QuoteDraftUpdate, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.update_draft(extraction_id, draft_update)

    @router.post(ApiPaths.QUOTE_DRAFT_RESET)
    async def reset_draft(extraction_id: str, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.reset_draft(extraction_id)

    @router.post(ApiPaths.DRAFT_POSITIONS)
    async def add_position(extraction_id: str, position_input: DraftPositionInput, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.add_position(extraction_id, position_input)

    @router.put(ApiPaths.DRAFT_POSITIONS_ORDER)
    async def order_positions(extraction_id: str, order: DraftPositionOrder, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.order_positions(extraction_id, order)

    @router.patch(ApiPaths.DRAFT_POSITION)
    async def update_position(extraction_id: str, position_id: str, position_update: DraftPositionUpdate, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.update_position(extraction_id, position_id, position_update)

    @router.delete(ApiPaths.DRAFT_POSITION)
    async def delete_position(extraction_id: str, position_id: str, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.delete_position(extraction_id, position_id)

    # «Nebenkosten ausweisen»: the one-off costs of the position as a position of their own right below it.
    @router.post(ApiPaths.DRAFT_POSITION_ANCILLARY)
    async def show_ancillary(extraction_id: str, position_id: str, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.show_ancillary(extraction_id, position_id)

    # Purchase prices for the salesperson's P-Konfig; tries out values without saving them.
    @router.post(ApiPaths.DRAFT_POSITION_CONFIGURATION)
    async def configure_position(
        extraction_id: str, position_id: str, request: PositionConfigurationRequest, user: CurrentUser
    ) -> PositionConfiguration:
        return await quote_draft_controller.configure_position(extraction_id, position_id, request)

    @router.patch(ApiPaths.DRAFT_REVIEW_ITEM)
    async def update_review_item(extraction_id: str, item_id: str, item_update: ReviewItemUpdate, user: CurrentUser) -> QuoteDraft:
        return await quote_draft_controller.update_review_item(extraction_id, item_id, item_update.resolved)

    # «Anweisung an das Tool»: does the salesperson's instruction on the positions at once and says what changed.
    @router.post(ApiPaths.DRAFT_INSTRUCTION)
    async def run_instruction(extraction_id: str, instruction: DraftInstruction, user: CurrentUser) -> InstructionResult:
        return await quote_draft_controller.run_instruction(extraction_id, instruction)

    return router
