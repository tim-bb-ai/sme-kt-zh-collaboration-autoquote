from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.staff_directory import StaffDirectory, StaffMember, StaffOverview
from auto_quote.routes.paths import ApiPaths


# People who are not in the staff list yet, added in the admin (Tim, 15.12.2026).
def create_staff_router(staff_directory: StaffDirectory, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    @router.get(ApiPaths.STAFF)
    async def get_staff(user: CurrentUser) -> StaffOverview:
        return staff_directory.overview()

    @router.post(ApiPaths.STAFF)
    async def add_member(person: StaffMember, user: CurrentUser) -> StaffOverview:
        return staff_directory.add_member(person)

    @router.put(ApiPaths.STAFF_MEMBER)
    async def update_member(member_id: str, person: StaffMember, user: CurrentUser) -> StaffOverview:
        return staff_directory.update_member(member_id, person)

    @router.delete(ApiPaths.STAFF_MEMBER)
    async def delete_member(member_id: str, user: CurrentUser) -> StaffOverview:
        return staff_directory.delete_member(member_id)

    return router
