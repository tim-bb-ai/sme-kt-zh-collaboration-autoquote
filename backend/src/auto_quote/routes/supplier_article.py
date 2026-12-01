from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.supplier_article import SupplierArticleController, UploadedFile
from auto_quote.controllers.supplier_directory import Supplier
from auto_quote.errors import NotFoundError
from auto_quote.models.supplier_article import SupplierArticleReadResult
from auto_quote.routes.paths import ApiPaths


SUPPLIER_ARTICLES_FROM_URL = f"{ApiPaths.API}/extractions/{{extraction_id}}/supplier-articles/from-url"
SUPPLIER_ARTICLES_FROM_OFFER = f"{ApiPaths.API}/extractions/{{extraction_id}}/supplier-articles/from-offer"
SUPPLIER = f"{ApiPaths.API}/suppliers/{{supplier_number}}"


def create_supplier_article_router(supplier_article_controller: SupplierArticleController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    # Source «URL mit Screenshot»: the model reads the article from the supplier's page and its prices from the screenshots.
    @router.post(SUPPLIER_ARTICLES_FROM_URL)
    async def read_from_url(
        extraction_id: str,
        user: CurrentUser,
        url: Annotated[str, Form()] = "",
        supplier_number: Annotated[str, Form()] = "",
        files: Annotated[list[UploadFile] | None, File()] = None,
    ) -> SupplierArticleReadResult:
        images = [await _uploaded(file) for file in files or []]
        return await supplier_article_controller.read_from_url(extraction_id, url, supplier_number, images)

    # Source «Lieferantenofferte»: an attachment of the run's mails (attachment_id) or an uploaded file.
    @router.post(SUPPLIER_ARTICLES_FROM_OFFER)
    async def read_from_offer(
        extraction_id: str,
        user: CurrentUser,
        supplier_number: Annotated[str, Form()] = "",
        attachment_id: Annotated[str, Form()] = "",
        file: Annotated[UploadFile | None, File()] = None,
    ) -> SupplierArticleReadResult:
        upload = await _uploaded(file) if file is not None else None
        return await supplier_article_controller.read_from_offer(extraction_id, supplier_number, attachment_id or None, upload)

    # A supplier from bb's supplier list: name and the currency bb buys in.
    @router.get(SUPPLIER)
    async def get_supplier(supplier_number: str, user: CurrentUser) -> Supplier:
        supplier = (
            supplier_article_controller.supplier_directory.find(supplier_number) if supplier_article_controller.supplier_directory else None
        )
        if supplier is None:
            raise NotFoundError("Lieferant", supplier_number)
        return supplier

    return router


async def _uploaded(file: UploadFile) -> UploadedFile:
    return UploadedFile(file_name=file.filename or "datei", content_type=file.content_type or "", data=await file.read())
