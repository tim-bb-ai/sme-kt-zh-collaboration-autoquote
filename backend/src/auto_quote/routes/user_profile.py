from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.user_profile import UserProfileController
from auto_quote.models.user_profile import UserProfile, UserProfileInput
from auto_quote.routes.paths import ApiPaths


def create_user_profile_router(user_profile_controller: UserProfileController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    @router.get(ApiPaths.USER_PROFILE)
    async def get_profile(user: CurrentUser) -> UserProfile:
        return user_profile_controller.get_profile(user.id)

    @router.put(ApiPaths.USER_PROFILE)
    async def set_profile(profile: UserProfileInput, user: CurrentUser) -> UserProfile:
        return user_profile_controller.set_profile(user.id, profile)

    return router
