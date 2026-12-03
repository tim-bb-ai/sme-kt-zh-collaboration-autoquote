from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.app_settings import AppSettingsController
from auto_quote.models.app_settings import AppSettings
from auto_quote.routes.paths import ApiPaths


APP_SETTINGS = f"{ApiPaths.API}/settings"


def create_app_settings_router(app_settings_controller: AppSettingsController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    @router.get(APP_SETTINGS)
    async def get_settings(user: CurrentUser) -> AppSettings:
        return app_settings_controller.get_settings()

    @router.put(APP_SETTINGS)
    async def set_settings(settings: AppSettings, user: CurrentUser) -> AppSettings:
        return app_settings_controller.set_settings(settings)

    return router
