from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.translation import TranslationController
from auto_quote.models.quote_draft import QuoteTranslation, TranslatedText
from auto_quote.routes.paths import ApiPaths


# The translated texts of a quote in English, French or Italian, for the salesperson to check and correct.
def create_translation_router(translation_controller: TranslationController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    @router.get(ApiPaths.QUOTE_DRAFT_TRANSLATION)
    async def get_translation(extraction_id: str, user: CurrentUser) -> QuoteTranslation:
        return await translation_controller.quote_translation(extraction_id)

    @router.put(ApiPaths.QUOTE_DRAFT_TRANSLATION)
    async def set_translation(extraction_id: str, translated: TranslatedText, user: CurrentUser) -> QuoteTranslation:
        return await translation_controller.set_translation(extraction_id, translated)

    return router
