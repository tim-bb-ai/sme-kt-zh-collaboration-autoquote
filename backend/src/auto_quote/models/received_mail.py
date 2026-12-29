from enum import StrEnum

from pydantic import BaseModel


# A customer mail the run was made from (see MailRequestController), with its attachments. The files themselves lie in the data
# folder (requests/<extraction id>/), outside the repository, because they hold customer data.


class AttachmentCategory(StrEnum):
    # The request itself, e.g. a filled-in order form or a letter.
    REQUEST = "request"
    # Information on a product: data sheet, product picture, supplier offer.
    PRODUCT = "product"
    # The customer's logo or artwork for the finishing.
    LOGO = "logo"
    # Signature images, disclaimers, old offers and anything else that does not belong to the request.
    IRRELEVANT = "irrelevant"


class CategorySource(StrEnum):
    RULE = "rule"
    MODEL = "model"
    SALESPERSON = "salesperson"


class ReceivedAttachment(BaseModel):
    id: str
    file_name: str
    content_type: str
    size: int
    inline: bool = False
    category: AttachmentCategory
    category_source: CategorySource
    # Why the attachment got its category, shown to the salesperson.
    reason: str = ""
    # Whether text could be read from it (PDF, Word, Excel, text); only readable request and product attachments go to the model.
    has_text: bool = False
    # Width and height of a logo picture; None for vector files, other attachments and mails from before 29.12.2026.
    pixels: tuple[int, int] | None = None
    # Whether a PDF logo still has fonts instead of outlines; None as long as the logo was not measured.
    live_fonts: bool | None = None
    # File name in the run's folder.
    stored_name: str


class ReceivedMail(BaseModel):
    id: str
    file_name: str
    subject: str
    sender_name: str
    sender_email: str
    recipients: list[str] = []
    sent_at: str = ""
    body: str
    message_id: str = ""
    attachments: list[ReceivedAttachment] = []
    create_timestamp: int


class AttachmentUpdate(BaseModel):
    category: AttachmentCategory
