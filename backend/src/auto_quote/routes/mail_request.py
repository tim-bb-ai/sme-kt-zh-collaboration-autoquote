from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.mail_request import EML_MEDIA_TYPE, MailRequestController, SampleRequest, SampleShipping
from auto_quote.models.extraction import Extraction, ReplyLanguage, SalesAnswersInput
from auto_quote.models.received_mail import AttachmentUpdate
from auto_quote.routes.paths import ApiPaths


SCRIPTABLE_TYPES = {"image/svg+xml", "text/html", "application/xhtml+xml", "text/xml", "application/xml"}


def create_mail_request_router(mail_request_controller: MailRequestController, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    # A customer mail dragged from Outlook (.msg) or saved as .eml starts a new run.
    @router.post(ApiPaths.MAIL_EXTRACTIONS)
    async def create_from_mail(
        user: CurrentUser,
        file: Annotated[UploadFile, File()],
        reply_language: Annotated[ReplyLanguage, Form()] = ReplyLanguage.SAME_AS_MESSAGE,
    ) -> Extraction:
        return await mail_request_controller.create_from_mail(file.filename or "mail.msg", await file.read(), reply_language)

    # A further mail of the customer, e.g. the answer to the follow-up, continues the run.
    @router.post(ApiPaths.EXTRACTION_MAILS)
    async def add_mail(extraction_id: str, user: CurrentUser, file: Annotated[UploadFile, File()]) -> Extraction:
        return await mail_request_controller.add_mail(extraction_id, file.filename or "mail.msg", await file.read())

    @router.post(ApiPaths.EXTRACTION_REEXTRACT)
    async def reextract(extraction_id: str, user: CurrentUser) -> Extraction:
        return await mail_request_controller.reextract(extraction_id)

    # Missing details answered by the salesperson, e.g. after a call to the customer.
    @router.post(ApiPaths.EXTRACTION_SALES_ANSWERS)
    async def answer(extraction_id: str, answers_input: SalesAnswersInput, user: CurrentUser) -> Extraction:
        return await mail_request_controller.answer(extraction_id, answers_input.answers)

    @router.patch(ApiPaths.EXTRACTION_ATTACHMENT)
    async def update_attachment(
        extraction_id: str, attachment_id: str, attachment_update: AttachmentUpdate, user: CurrentUser
    ) -> Extraction:
        return await mail_request_controller.update_attachment(extraction_id, attachment_id, attachment_update.category)

    @router.get(ApiPaths.EXTRACTION_ATTACHMENT)
    async def get_attachment(extraction_id: str, attachment_id: str, user: CurrentUser) -> Response:
        attachment, data = await mail_request_controller.get_attachment(extraction_id, attachment_id)
        media_type = attachment.content_type or "application/octet-stream"
        headers = {"Content-Disposition": f"inline; filename*=UTF-8''{_quote(attachment.file_name)}", "X-Content-Type-Options": "nosniff"}
        # A customer's SVG or HTML file may carry scripts: shown inline, it runs without them.
        if media_type in SCRIPTABLE_TYPES:
            headers["Content-Security-Policy"] = "sandbox"
        return Response(content=data, media_type=media_type, headers=headers)

    @router.get(ApiPaths.EXTRACTION_FOLLOW_UP_EML)
    async def get_follow_up_eml(extraction_id: str, user: CurrentUser) -> Response:
        file_name, data = await mail_request_controller.build_follow_up_eml(extraction_id)
        return Response(content=data, media_type=EML_MEDIA_TYPE, headers={"Content-Disposition": f'attachment; filename="{file_name}"'})

    # The graphic designers a request for layout proposals can go to: short sign and name.
    @router.get(ApiPaths.GRAPHIC_DESIGNERS)
    async def get_graphic_designers(user: CurrentUser) -> list[GraphicDesigner]:
        return [GraphicDesigner(code=member.code, name=member.name) for member in mail_request_controller.graphic_designers()]

    @router.get(ApiPaths.EXTRACTION_GRAPHIC_REQUEST_EML)
    async def get_graphic_request_eml(extraction_id: str, designer: str, user: CurrentUser, standard: bool = False) -> Response:
        file_name, data = await mail_request_controller.build_graphic_request_eml(extraction_id, designer, standard)
        return Response(content=data, media_type=EML_MEDIA_TYPE, headers={"Content-Disposition": f'attachment; filename="{file_name}"'})

    # Whether the customer asks for samples, with the rows the sample order would get (Tim, 14.12.2026).
    @router.get(ApiPaths.EXTRACTION_SAMPLE_REQUEST)
    async def get_sample_request(extraction_id: str, user: CurrentUser) -> SampleRequest:
        return await mail_request_controller.sample_request(extraction_id)

    # The sample order to the sample store as an Outlook draft: filled with the quote's articles, or the empty template.
    @router.get(ApiPaths.EXTRACTION_SAMPLE_ORDER_EML)
    async def get_sample_order_eml(
        extraction_id: str,
        user: CurrentUser,
        filled: bool = True,
        shipping: SampleShipping = SampleShipping.IMMEDIATE,
        quantities: Annotated[list[str] | None, Query()] = None,
    ) -> Response:
        file_name, data = await mail_request_controller.build_sample_order_eml(extraction_id, filled, shipping, quantities)
        return Response(content=data, media_type=EML_MEDIA_TYPE, headers={"Content-Disposition": f'attachment; filename="{file_name}"'})

    return router


class GraphicDesigner(BaseModel):
    code: str
    name: str


def _quote(file_name: str) -> str:
    from urllib.parse import quote

    return quote(file_name)
