import re
from datetime import date

from loguru import logger
from pydantic import ValidationError

from auto_quote.controllers.quote import QuoteController
from auto_quote.controllers.retrieval import RetrievalController
from auto_quote.controllers.translation import TranslationController
from auto_quote.errors import LLMResponseError, MissingQuoteError
from auto_quote.llm.llm import LLM, LLMMessage, LLMRole
from auto_quote.models.extraction import (
    ExtractedField,
    Extraction,
    ExtractionDatabase,
    ExtractionInput,
    ExtractionResult,
    FieldStatus,
    FollowUp,
    FollowUpType,
    QuoteAdjustmentInput,
    ReplyLanguage,
    get_latest_quote,
)
from auto_quote.models.extraction_configuration import ExtractionConfiguration, ExtractionConfigurationDatabase
from auto_quote.models.follow_up_configuration import FollowUpConfigurationDatabase
from auto_quote.models.quote import Quote
from auto_quote.models.quote_draft import ReviewItem, ReviewKind
from auto_quote.utils.extraction_prompt import (
    EXTRACTION_SYSTEM_PROMPT,
    build_extraction_json_schema,
    build_extraction_prompt,
    parse_extraction_result,
)
from auto_quote.utils.follow_up_prompt import build_follow_up_prompt, remove_placeholder_lines
from auto_quote.utils.ids import generate_id


EXTRACTION_RESULT_NAME = "extraction"
MISSING_STATUSES = {FieldStatus.MISSING, FieldStatus.PARTIAL}
# A textile needs its sizes: they come from the request or, at the latest, from the answer to the follow-up (Tim, 30.11.2026).
SIZES_FIELD = "groessen"
ARTICLE_FIELD = "artikel"
TEXTILE_WORDS = re.compile(
    r"t-?shirt|polo|hoodie|pulli|pullover|sweat|jacke|weste|fleece|softshell|hemd|bluse|trikot|kapuzen|textil", re.IGNORECASE
)


class ExtractionController:
    def __init__(
        self,
        extraction_database: ExtractionDatabase,
        extraction_configuration_database: ExtractionConfigurationDatabase,
        follow_up_configuration_database: FollowUpConfigurationDatabase,
        retrieval_controller: RetrievalController,
        quote_controller: QuoteController,
        llm: LLM,
        # Prints the quote in its language (see TranslationController); None prints the texts as they are.
        translation_controller: TranslationController | None = None,
    ):
        self.extraction_database = extraction_database
        self.extraction_configuration_database = extraction_configuration_database
        self.follow_up_configuration_database = follow_up_configuration_database
        self.retrieval_controller = retrieval_controller
        self.quote_controller = quote_controller
        self.llm = llm
        self.translation_controller = translation_controller

    async def create_extraction(self, extraction_input: ExtractionInput) -> Extraction:
        extraction_configuration = await self.extraction_configuration_database.get_extraction_configuration()
        extracted_fields = await self._extract_fields(extraction_configuration=extraction_configuration, message=extraction_input.message)
        missing_fields = _missing_fields(extracted_fields)

        # A quote is only worth building once every required detail is known; until then the follow-up asks for them.
        similar_documents = (
            [] if missing_fields else await self.retrieval_controller.retrieve_similar_documents(query=extraction_input.message)
        )
        quote = (
            None
            if missing_fields
            else await self.quote_controller.build_quote(
                message=extraction_input.message, extracted_fields=extracted_fields, similar_documents=similar_documents
            )
        )

        follow_up = await self._write_follow_up(
            message=extraction_input.message,
            extracted_fields=extracted_fields,
            missing_fields=missing_fields,
            reply_language=extraction_input.reply_language,
            quote=quote,
        )
        extraction_result = ExtractionResult(fields=extracted_fields, similar_documents=similar_documents, quote=quote, follow_up=follow_up)
        return await self.extraction_database.create_extraction(extraction_input=extraction_input, extraction_result=extraction_result)

    # A further customer mail (e.g. the answer to the follow-up) continues the run: the details are read again from the whole message,
    # and a quote is built once nothing required is missing. An existing quote and the draft stay as they are; the salesperson adjusts
    # them. The reply email is written again for the new state.
    async def get_extraction(self, extraction_id: str) -> Extraction:
        return await self.extraction_database.get_extraction_by_id(extraction_id)

    async def continue_extraction(self, extraction: Extraction, message: str) -> Extraction:
        extraction_configuration = await self.extraction_configuration_database.get_extraction_configuration()
        extracted_fields = await self._extract_fields(extraction_configuration=extraction_configuration, message=message)
        missing_fields = _missing_fields(extracted_fields)
        latest_quote = get_latest_quote(extraction)
        similar_documents = extraction.similar_documents
        new_quote = None
        if not missing_fields and latest_quote is None:
            similar_documents = await self.retrieval_controller.retrieve_similar_documents(query=message)
            new_quote = await self.quote_controller.build_quote(
                message=message, extracted_fields=extracted_fields, similar_documents=similar_documents
            )
        follow_up = await self._write_follow_up(
            message=message,
            extracted_fields=extracted_fields,
            missing_fields=missing_fields,
            reply_language=extraction.reply_language,
            quote=latest_quote or new_quote,
        )
        changes: dict = {"message": message, "fields": extracted_fields, "similar_documents": similar_documents}
        if extraction.adjustments:
            last_adjustment = extraction.adjustments[-1].model_copy(update={"follow_up": follow_up})
            changes["adjustments"] = [*extraction.adjustments[:-1], last_adjustment]
        else:
            changes["follow_up"] = follow_up
        if new_quote is None and extraction.draft is not None and latest_quote is not None:
            notice = ReviewItem(id=generate_id(), kind=ReviewKind.NEW_MAIL, text="Neue Mail des Kunden nach der Offerte: Positionen prüfen")
            changes["draft"] = extraction.draft.model_copy(update={"review_items": [*extraction.draft.review_items, notice]})
        if new_quote is not None:
            changes["quote"] = new_quote
            # A draft made while details were missing has no positions yet; it is made again from the new quote.
            if extraction.draft is not None:
                changes["draft"] = extraction.draft.model_copy(update={"outdated": True})
        return await self.extraction_database.save_extraction(extraction.model_copy(update=changes))

    # The similar documents are reused, and the email is written again so it matches the adjusted quote. A draft edited in the
    # one-screen view is what gets adjusted; it is made again from the adjusted quote afterwards.
    async def adjust_quote(self, extraction_id: str, adjustment_input: QuoteAdjustmentInput) -> Extraction:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        latest_quote = _get_latest_quote(extraction)
        quote = await self.quote_controller.adjust_quote(
            message=extraction.message,
            extracted_fields=extraction.fields,
            similar_documents=extraction.similar_documents,
            quote=latest_quote,
            feedback=adjustment_input.feedback,
        )
        follow_up = await self._write_follow_up(
            message=extraction.message,
            extracted_fields=extraction.fields,
            missing_fields=[],
            reply_language=extraction.reply_language,
            quote=quote,
        )
        adjusted = await self.extraction_database.add_quote_adjustment(
            extraction_id=extraction_id, adjustment_input=adjustment_input, quote=quote, follow_up=follow_up
        )
        if adjusted.draft is None:
            return adjusted
        return await self.extraction_database.save_draft(extraction_id, adjusted.draft.model_copy(update={"outdated": True}))

    async def render_quote_pdf(self, extraction_id: str) -> bytes:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        # bb's quote always carries the day it is printed (Tim, 30.11.2026), also when the quote itself was made earlier.
        issue_date = date.today()
        quote = _get_latest_quote(extraction)
        if self.translation_controller is not None:
            quote = await self.translation_controller.quote_for_output(extraction) or quote
        return self.quote_controller.render_quote_pdf(quote=quote, issue_date=issue_date)

    async def _write_follow_up(
        self,
        message: str,
        extracted_fields: list[ExtractedField],
        missing_fields: list[ExtractedField],
        reply_language: ReplyLanguage,
        quote: Quote | None,
    ) -> FollowUp:
        follow_up_configuration = await self.follow_up_configuration_database.get_follow_up_configuration()
        follow_up_prompt = build_follow_up_prompt(
            configuration=follow_up_configuration,
            message=message,
            extracted_fields=extracted_fields,
            missing_fields=missing_fields,
            reply_language=reply_language,
            quote=quote,
        )
        email = await self.llm.generate_text(
            messages=[
                LLMMessage(role=LLMRole.SYSTEM, content=follow_up_configuration.system_prompt),
                LLMMessage(role=LLMRole.USER, content=follow_up_prompt),
            ]
        )
        return FollowUp(
            type=FollowUpType.MISSING_INFORMATION if missing_fields else FollowUpType.QUOTE,
            missing_field_keys=[field.key for field in missing_fields],
            email=remove_placeholder_lines(email),
        )

    async def _extract_fields(self, extraction_configuration: ExtractionConfiguration, message: str) -> list[ExtractedField]:
        extraction_prompt = build_extraction_prompt(
            description=extraction_configuration.description, fields=extraction_configuration.fields, message=message
        )
        result = await self.llm.generate_json(
            messages=[
                LLMMessage(role=LLMRole.SYSTEM, content=EXTRACTION_SYSTEM_PROMPT),
                LLMMessage(role=LLMRole.USER, content=extraction_prompt),
            ],
            json_schema=build_extraction_json_schema(fields=extraction_configuration.fields),
            schema_name=EXTRACTION_RESULT_NAME,
        )
        try:
            return parse_extraction_result(result=result, fields=extraction_configuration.fields)
        except (KeyError, TypeError, ValidationError) as e:
            logger.error(f"Error parsing the extraction for configuration {extraction_configuration.id}: {e}")
            raise LLMResponseError(
                f"The model returned an extraction that does not match configuration {extraction_configuration.id}"
            ) from e


def _get_latest_quote(extraction: Extraction) -> Quote:
    latest_quote = get_latest_quote(extraction)
    if latest_quote is None:
        raise MissingQuoteError(f"Extraction {extraction.id} has no quote")
    return latest_quote


# Required details that are missing, and the sizes when a textile is asked for without them.
def _missing_fields(fields: list[ExtractedField]) -> list[ExtractedField]:
    missing = [field for field in fields if field.is_required and field.status in MISSING_STATUSES]
    article = next((field for field in fields if field.key == ARTICLE_FIELD), None)
    sizes = next((field for field in fields if field.key == SIZES_FIELD), None)
    if sizes is not None and sizes.status in MISSING_STATUSES and article is not None and TEXTILE_WORDS.search(str(article.value or "")):
        missing.append(sizes)
    return missing
