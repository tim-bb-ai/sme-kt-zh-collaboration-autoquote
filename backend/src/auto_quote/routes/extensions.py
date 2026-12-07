from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.document_slots import DocumentSlotController, DocumentSlotStatus
from auto_quote.extensions import ExtensionPanel, Extensions
from auto_quote.routes.paths import ApiPaths


EXTENSION_PANELS = f"{ApiPaths.API}/extensions/panels"
ADMIN_DOCUMENTS = f"{ApiPaths.API}/admin/documents"


# The buttons of the local extensions next to the P-Konfig, and the documents of the admin area (see DocumentSlotController).
def create_extensions_router(
    extensions: Extensions, document_slot_controller: DocumentSlotController, auth_provider: AuthProvider
) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    @router.get(EXTENSION_PANELS)
    async def get_panels(user: CurrentUser) -> list[ExtensionPanel]:
        return extensions.panels()

    @router.get(ADMIN_DOCUMENTS)
    async def list_documents(user: CurrentUser) -> list[DocumentSlotStatus]:
        return document_slot_controller.list()

    @router.get(f"{ADMIN_DOCUMENTS}/{{document_id}}/file")
    async def download_document(document_id: str, user: CurrentUser) -> FileResponse:
        path = document_slot_controller.file(document_id)
        return FileResponse(path, filename=path.name)

    @router.put(f"{ADMIN_DOCUMENTS}/{{document_id}}")
    async def replace_document(document_id: str, user: CurrentUser, file: Annotated[UploadFile, File()]) -> DocumentSlotStatus:
        return document_slot_controller.replace(document_id, file.filename or "", await file.read())

    @router.post(f"{ADMIN_DOCUMENTS}/{{document_id}}/restore/{{version}}")
    async def restore_document(document_id: str, version: str, user: CurrentUser) -> DocumentSlotStatus:
        return document_slot_controller.restore(document_id, version)

    return router
