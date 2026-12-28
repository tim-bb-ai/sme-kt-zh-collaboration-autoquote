from abc import ABC, abstractmethod
from enum import StrEnum

from pydantic import BaseModel, Field

from auto_quote.models.indexed_document import DocumentCategory
from auto_quote.models.quote import Quote
from auto_quote.models.quote_draft import QuoteDraft
from auto_quote.models.received_mail import ReceivedMail


class FieldStatus(StrEnum):
    FOUND = "FOUND"
    ASSUMED = "ASSUMED"
    PARTIAL = "PARTIAL"
    MISSING = "MISSING"


class ReplyLanguage(StrEnum):
    SAME_AS_MESSAGE = "same_as_message"
    ENGLISH = "en"
    FRENCH = "fr"
    GERMAN = "de"
    ITALIAN = "it"


class FollowUpType(StrEnum):
    MISSING_INFORMATION = "missing_information"
    QUOTE = "quote"


class ExtractionInput(BaseModel):
    message: str = Field(min_length=1)
    reply_language: ReplyLanguage = ReplyLanguage.SAME_AS_MESSAGE


class ExtractedField(BaseModel):
    key: str
    label: str
    is_required: bool
    value: str | int | float | bool | None
    status: FieldStatus
    evidence: str | None


class FollowUp(BaseModel):
    type: FollowUpType
    missing_field_keys: list[str]
    email: str


class SimilarDocument(BaseModel):
    file_name: str
    category: DocumentCategory
    summary: str
    similarity: float


# An article the model saw in a picture of the request, when the text names none (Tim, 28.12.2026): what it is, and the words the online
# shop is searched with.
class PictureArticle(BaseModel):
    file_name: str
    description: str
    search_texts: list[str]


class ExtractionResult(BaseModel):
    fields: list[ExtractedField]
    similar_documents: list[SimilarDocument]
    quote: Quote | None
    follow_up: FollowUp
    picture_articles: list[PictureArticle] = []


class QuoteAdjustmentInput(BaseModel):
    feedback: str = Field(min_length=1)


class QuoteAdjustment(QuoteAdjustmentInput):
    quote: Quote
    follow_up: FollowUp
    create_timestamp: int


# The top-level quote and follow-up are those of the first run; each adjustment keeps the ones it produced. The draft is the quote the
# salesperson edits in the one-screen view; once it exists, it is the quote that is printed and calculated.
# A missing detail the salesperson answered himself, e.g. the sizes after a call to the customer (Tim, 01.12.2026).
class SalesAnswer(BaseModel):
    key: str
    label: str
    value: str


class SalesAnswersInput(BaseModel):
    answers: list[SalesAnswer]


class Extraction(ExtractionInput, ExtractionResult):
    id: str
    # Empty only for a quote started without a request (see started_empty), until a customer mail is added.
    message: str = ""
    # Started by the salesperson as an empty quote, without a request to read (Tim, 24.12.2026).
    started_empty: bool = False
    adjustments: list[QuoteAdjustment]
    draft: QuoteDraft | None = None
    # The customer mails the run was made from, oldest first; empty for a run started from pasted text.
    mails: list[ReceivedMail] = []
    # Read together with the mails, as if the customer had written them; a later answer to the same detail replaces the earlier one.
    sales_answers: list[SalesAnswer] = []
    # The person who started the run, as set in the admin (see UserProfileController); empty when none was set.
    created_by: str = ""
    create_timestamp: int
    update_timestamp: int


class ExtractionDatabase(ABC):
    """
    Keeps every pipeline run and its quote adjustments as a log, shared by all users. Lookups by id raise NotFoundError when the
    extraction does not exist.
    """

    @abstractmethod
    async def create_extraction(self, extraction_input: ExtractionInput, extraction_result: ExtractionResult) -> Extraction:
        pass

    @abstractmethod
    async def get_extraction_by_id(self, extraction_id: str) -> Extraction:
        pass

    # A run without a request: nothing was read, the salesperson fills in the draft by hand.
    @abstractmethod
    async def create_empty_extraction(self, created_by: str) -> Extraction:
        pass

    # Stores the whole extraction as given, e.g. after a further customer mail changed the message and the result.
    @abstractmethod
    async def save_extraction(self, extraction: Extraction) -> Extraction:
        pass

    # Replaces the draft; None removes it, so it is made again from the latest quote.
    @abstractmethod
    async def save_draft(self, extraction_id: str, draft: QuoteDraft | None) -> Extraction:
        pass

    @abstractmethod
    async def add_quote_adjustment(
        self, extraction_id: str, adjustment_input: QuoteAdjustmentInput, quote: Quote, follow_up: FollowUp
    ) -> Extraction:
        pass


# The draft, once it exists, else the latest quote of the model. A draft made while details were missing counts from its first position.
def get_latest_quote(extraction: Extraction) -> Quote | None:
    draft = get_current_draft(extraction)
    if draft is not None:
        return draft.to_quote()
    return extraction.adjustments[-1].quote if extraction.adjustments else extraction.quote


# The draft when it is what the salesperson works on (not outdated by an adjustment of the model, and not empty without a quote).
def get_current_draft(extraction: Extraction) -> QuoteDraft | None:
    model_quote = extraction.adjustments[-1].quote if extraction.adjustments else extraction.quote
    draft = extraction.draft
    if draft is not None and not draft.outdated and (draft.positions or model_quote is not None):
        return draft
    return None


def get_latest_follow_up(extraction: Extraction) -> FollowUp:
    return extraction.adjustments[-1].follow_up if extraction.adjustments else extraction.follow_up
