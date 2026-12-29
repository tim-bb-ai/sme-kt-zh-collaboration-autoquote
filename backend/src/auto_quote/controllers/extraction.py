import asyncio
import re
from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from loguru import logger
from pydantic import BaseModel, ValidationError

from auto_quote.controllers.customer_directory import LIST_EVIDENCE, CustomerDirectory
from auto_quote.controllers.onlineshop import without_link_variants
from auto_quote.controllers.quote import QuoteController
from auto_quote.controllers.quote_draft import (
    ARTICLE_NUMBER_FIELD_KEYS,
    COMPANY_FIELD_KEYS,
    EMAIL_FIELD_KEYS,
    MESSAGE_KIND_FIELD_KEYS,
    MESSAGE_KIND_SAMPLE,
    MESSAGE_KINDS_WITHOUT_QUOTE,
    POSTAL_CITY_FIELD_KEYS,
    STREET_FIELD_KEYS,
    WISH_DATE_FIELD_KEYS,
)
from auto_quote.controllers.retrieval import RetrievalController
from auto_quote.controllers.staff_directory import StaffDirectory
from auto_quote.controllers.translation import TranslationController
from auto_quote.controllers.usage import assign_run
from auto_quote.errors import ConflictError, LLMResponseError, MissingQuoteError
from auto_quote.extensions import Extensions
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
    PictureArticle,
    QuoteAdjustmentInput,
    ReplyLanguage,
    SimilarDocument,
    get_current_draft,
    get_latest_follow_up,
    get_latest_quote,
)
from auto_quote.models.extraction_configuration import ExtractionConfiguration, ExtractionConfigurationDatabase
from auto_quote.models.follow_up_configuration import FollowUpConfigurationDatabase
from auto_quote.models.quote import Quote, QuoteCurrency, QuoteLineType
from auto_quote.models.quote_draft import ReviewItem, ReviewKind, article_names
from auto_quote.utils.extraction_prompt import (
    EXTRACTION_SYSTEM_PROMPT,
    build_extraction_json_schema,
    build_extraction_prompt,
    parse_extraction_result,
)
from auto_quote.utils.follow_up_prompt import build_follow_up_prompt, remove_placeholder_lines
from auto_quote.utils.ids import generate_id
from auto_quote.utils.offer_text import printed_quote
from auto_quote.utils.picture_prompt import (
    PICTURE_RESULT_NAME,
    PICTURE_SYSTEM_PROMPT,
    RequestPicture,
    build_picture_prompt,
    build_picture_schema,
    parse_picture_result,
    readable_pictures,
)
from auto_quote.utils.request_checks import earlier_order, late_wish


EXTRACTION_RESULT_NAME = "extraction"
MISSING_STATUSES = {FieldStatus.MISSING, FieldStatus.PARTIAL}
# A textile without sizes is quoted at once and the reply asks for them (Tim, 28.12.2026; before, the quote waited for the sizes).
SIZES_QUESTION = "Which sizes, and how many pieces of each size"
SIZES_PRICE = "The quoted price is for the sizes {sizes}; the sizes {others} have another price, which we quote once we know the split"
# The reply names the earliest day when the wished one is not possible (Tim, 28.12.2026).
LATE_WISH_NOTE = (
    "Delivery by the wished date ({wish}) is not possible. When the customer orders today, delivery is possible on about {earliest} at the "
    "earliest: name this date"
)
ARTICLE_FIELD = "artikel"
QUANTITY_FIELD = "menge"
# The sender of the customer's mail in the message («Von: Name <address>»).
_MAIL_DAY = re.compile(r"^=== [^\n=]{1,60} vom (\d{4}-\d{2}-\d{2}) ===$", re.MULTILINE)
_SENDER = re.compile(r"^Von:.*?<?([\w.+-]+@[\w.-]+)>?\s*$", re.MULTILINE)


# What the tool makes of a request: a quote with its reply, a question to the customer, or neither.
class _Answer(BaseModel):
    follow_up: FollowUp
    quote: Quote | None = None
    similar_documents: list[SimilarDocument] = []
    picture_articles: list[PictureArticle] = []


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
        # bb's quote rate of a currency (CHF per unit, see «Wechselkurse» in the admin), for a PDF in EUR, GBP or USD; None: CHF only.
        exchange_rate: Callable[[str], float | None] | None = None,
        # Phone and email of the salesperson (VK) for «Kundenbetreuung» on the quote; None prints the name alone.
        staff_directory: StaffDirectory | None = None,
        extensions: Extensions | None = None,
        # bb's customer list: company and address of a known customer count as found (see _with_known_customer); None: not used.
        customer_directory: CustomerDirectory | None = None,
    ):
        self.extraction_database = extraction_database
        self.extraction_configuration_database = extraction_configuration_database
        self.follow_up_configuration_database = follow_up_configuration_database
        self.retrieval_controller = retrieval_controller
        self.quote_controller = quote_controller
        self.llm = llm
        self.translation_controller = translation_controller
        self.exchange_rate = exchange_rate
        self.staff_directory = staff_directory
        # Local extensions may leave out the template's notice (see LocalExtension.shows_notice).
        self.extensions = extensions or Extensions()
        self.customer_directory = customer_directory

    # pictures: those of the request that may show the article; they are only looked at when the text names none.
    async def create_extraction(self, extraction_input: ExtractionInput, pictures: list[RequestPicture] | None = None) -> Extraction:
        extraction_configuration = await self.extraction_configuration_database.get_extraction_configuration()
        extracted_fields = await self._extract_fields(extraction_configuration=extraction_configuration, message=extraction_input.message)
        extracted_fields = self._with_known_customer(extracted_fields, extraction_input.message)
        answer = await self._answer_request(extraction_input.message, extracted_fields, extraction_input.reply_language, pictures or [])
        extraction_result = ExtractionResult(
            fields=extracted_fields,
            similar_documents=answer.similar_documents,
            quote=answer.quote,
            follow_up=answer.follow_up,
            picture_articles=answer.picture_articles,
        )
        extraction = await self.extraction_database.create_extraction(
            extraction_input=extraction_input, extraction_result=extraction_result
        )
        # The model calls that built the run count for it.
        assign_run(extraction.id)
        return extraction

    # What the customer gets (Tim, 28.12.2026). Neither quote nor mail: a complaint or advertising, a request for nothing but a sample
    # (the sample order is enough), an earlier order named by its number (the salesperson looks up the article there and enters it) and
    # an article shown only in a picture (the salesperson chooses among similar ones; the reply is written for the quote then). Sales
    # reads why (see quote_draft.py). answered: the salesperson filled in details, so the quote is wanted.
    async def _answer_request(
        self,
        message: str,
        extracted_fields: list[ExtractedField],
        reply_language: ReplyLanguage,
        pictures: list[RequestPicture],
        answered: bool = False,
    ) -> _Answer:
        no_mail = FollowUp(type=FollowUpType.QUOTE, missing_field_keys=[], email="")
        if not answered and _is_kind(extracted_fields, (*MESSAGE_KINDS_WITHOUT_QUOTE, MESSAGE_KIND_SAMPLE)):
            return _Answer(follow_up=no_mail)
        missing_fields, similar_documents, quote = await self._build_quote(message, extracted_fields)
        found: list[PictureArticle] = []
        if quote is None and any(field.key == ARTICLE_FIELD for field in missing_fields):
            found = await self._articles_in_pictures(message, pictures)
            if earlier_order(message):
                keys = [field.key for field in missing_fields]
                return _Answer(
                    follow_up=FollowUp(type=FollowUpType.MISSING_INFORMATION, missing_field_keys=keys, email=""), picture_articles=found
                )
            if found:
                missing_fields = [field for field in missing_fields if field.key != ARTICLE_FIELD]
                if not missing_fields or _only_quantity_missing(missing_fields):
                    return _Answer(follow_up=no_mail, picture_articles=found)
        follow_up = await self._write_follow_up(
            message=message,
            extracted_fields=extracted_fields,
            missing_fields=missing_fields,
            reply_language=reply_language,
            quote=quote,
        )
        return _Answer(follow_up=follow_up, quote=quote, similar_documents=similar_documents, picture_articles=found)

    # Without an answer of the model the request goes on as one without a picture.
    async def _articles_in_pictures(self, message: str, pictures: list[RequestPicture]) -> list[PictureArticle]:
        readable = await asyncio.to_thread(readable_pictures, pictures)
        if not readable:
            return []
        names = [picture.file_name for picture, _ in readable]
        try:
            result = await self.llm.generate_json(
                messages=[
                    LLMMessage(role=LLMRole.SYSTEM, content=PICTURE_SYSTEM_PROMPT),
                    LLMMessage(role=LLMRole.USER, content=build_picture_prompt(message, names), images=[url for _, url in readable]),
                ],
                json_schema=build_picture_schema(),
                schema_name=PICTURE_RESULT_NAME,
            )
            return parse_picture_result(result, names)
        except (LLMResponseError, TypeError, ValidationError) as e:
            logger.warning(f"The pictures of the request could not be described: {e}")
            return []

    # A quote is only worth building once every required detail is known; until then the follow-up asks for them. When only the quantity
    # is missing, shop articles are quoted with the shop's smallest quantities and the salesperson asks the customer (Tim, 14.12.2026); without
    # a shop article there is no such quantity, and the follow-up asks for it. Returns what is still missing, the documents and the quote.
    async def _build_quote(
        self, message: str, extracted_fields: list[ExtractedField]
    ) -> tuple[list[ExtractedField], list[SimilarDocument], Quote | None]:
        missing_fields = _missing_fields(extracted_fields)
        # A budget without a quantity («as many as possible for CHF 1500») is quoted with the quantity that fits it.
        budget_given = self.quote_controller.budget_of(extracted_fields) is not None
        quantity_missing = _only_quantity_missing(missing_fields, budget_given)
        if missing_fields and not quantity_missing:
            return missing_fields, [], None
        similar_documents = await self.retrieval_controller.retrieve_similar_documents(query=message)
        quote = await self.quote_controller.build_quote(
            message=message,
            extracted_fields=extracted_fields,
            similar_documents=similar_documents,
            quantity_missing=quantity_missing,
        )
        if quantity_missing and not self.quote_controller.has_minimum_quantities(quote):
            return missing_fields, [], None
        return [], similar_documents, quote

    # A further customer mail (e.g. the answer to the follow-up) continues the run: the details are read again from the whole message,
    # and a quote is built once nothing required is missing. An existing quote and the draft stay as they are; the salesperson adjusts
    # them. The reply email is written again for the new state.
    async def get_extraction(self, extraction_id: str) -> Extraction:
        return await self.extraction_database.get_extraction_by_id(extraction_id)

    async def continue_extraction(self, extraction: Extraction, message: str, pictures: list[RequestPicture] | None = None) -> Extraction:
        extraction_configuration = await self.extraction_configuration_database.get_extraction_configuration()
        extracted_fields = await self._extract_fields(extraction_configuration=extraction_configuration, message=message)
        extracted_fields = self._with_known_customer(extracted_fields, message)
        latest_quote = get_latest_quote(extraction)
        current_draft = get_current_draft(extraction)
        articles = article_names(current_draft) if current_draft is not None else []
        similar_documents, picture_articles = extraction.similar_documents, extraction.picture_articles
        new_quote = None
        if latest_quote is None:
            answer = await self._answer_request(
                message, extracted_fields, extraction.reply_language, pictures or [], answered=bool(extraction.sales_answers)
            )
            follow_up, new_quote, picture_articles = answer.follow_up, answer.quote, answer.picture_articles
            if new_quote is not None:
                similar_documents = answer.similar_documents
        else:
            missing_fields = _missing_fields(extracted_fields)
            # The quote already stands on the minimum quantity.
            if _only_quantity_missing(missing_fields):
                missing_fields = []
            follow_up = await self._write_follow_up(
                message=message,
                extracted_fields=extracted_fields,
                missing_fields=missing_fields,
                reply_language=extraction.reply_language,
                quote=latest_quote,
                articles=articles,
            )
        changes: dict = {
            "message": message,
            "fields": extracted_fields,
            "similar_documents": similar_documents,
            "picture_articles": picture_articles,
            **_with_follow_up(extraction, follow_up),
        }
        if new_quote is None and extraction.draft is not None and latest_quote is not None:
            notice = ReviewItem(id=generate_id(), kind=ReviewKind.NEW_MAIL, text="Neue Mail des Kunden nach der Offerte: Positionen prüfen")
            draft_changes: dict = {"review_items": [*extraction.draft.review_items, notice]}
            if current_draft is not None:
                draft_changes["reply_articles"] = articles
            changes["draft"] = extraction.draft.model_copy(update=draft_changes)
        if extraction.started_empty and not extraction.message and extraction.draft is not None:
            # The first mail of a quote started empty: the draft takes over what it says (see _with_request in quote_draft.py).
            draft = changes.get("draft", extraction.draft)
            changes["draft"] = draft.model_copy(update={"outdated": True})
        if new_quote is not None:
            changes["quote"] = new_quote
            # A draft made while details were missing has no positions yet; it is made again from the new quote.
            if extraction.draft is not None:
                changes["draft"] = extraction.draft.model_copy(update={"outdated": True, "reply_articles": None})
        elif latest_quote is None and extraction.draft is not None and not extraction.started_empty:
            # Still no quote: the points to check are read again from the new state (e.g. a picture that shows the article after all).
            changes["draft"] = extraction.draft.model_copy(update={"outdated": True, "reply_articles": None})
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
        # The reply was just written for the adjusted quote.
        outdated = adjusted.draft.model_copy(update={"outdated": True, "reply_articles": None})
        return await self.extraction_database.save_draft(extraction_id, outdated)

    # The reply mail for the quote as it is now. It is written while the request is read; when the salesperson added or removed articles
    # since then, it is written again, so it does not say an article is missing that is on the quote (Tim, 21.12.2026).
    async def current_follow_up(self, extraction_id: str) -> FollowUp:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        follow_up = get_latest_follow_up(extraction)
        draft = get_current_draft(extraction)
        # A quote started empty has no mail yet; it is written for the draft as it is now, each time, as nothing else says what changed.
        without_request = extraction.started_empty and not extraction.message
        if without_request and draft is None:
            raise ConflictError("Die Offerte hat noch keine Positionen. Bitte zuerst eine Position hinzufügen.")
        # Details the reply asks for are still missing. Without such a mail (see _answer_request) the articles the salesperson added count.
        if draft is None or (follow_up.type != FollowUpType.QUOTE and follow_up.email):
            return follow_up
        articles = article_names(draft)
        # A draft without reply_articles is older than the current reply mail (21.12.2026): its mail is written again once (Tim, 22.12.2026).
        unchanged = not articles or (draft.reply_articles is not None and set(articles) == set(draft.reply_articles))
        if unchanged and not without_request:
            return follow_up
        follow_up = await self._write_follow_up(
            message=extraction.message,
            extracted_fields=extraction.fields,
            missing_fields=[],
            reply_language=extraction.reply_language,
            quote=draft.to_quote(),
            articles=articles,
        )
        # Read again: the salesperson may have changed the draft while the model was writing.
        latest = await self.extraction_database.get_extraction_by_id(extraction_id)
        changes = _with_follow_up(latest, follow_up)
        if latest.draft is not None:
            changes["draft"] = latest.draft.model_copy(update={"reply_articles": articles})
        await self.extraction_database.save_extraction(latest.model_copy(update=changes))
        return follow_up

    async def render_quote_pdf(self, extraction_id: str) -> bytes:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        # bb's quote always carries the day it is printed (Tim, 30.11.2026), also when the quote itself was made earlier.
        issue_date = date.today()
        # Following positions of the same article print only what differs (see printed_lines).
        quote = printed_quote(_get_latest_quote(extraction)) or _get_latest_quote(extraction)
        if self.translation_controller is not None:
            quote = await self.translation_controller.quote_for_output(extraction) or quote
        draft = get_current_draft(extraction)
        if draft is not None and not self.extensions.shows_notice(draft):
            quote = quote.model_copy(update={"notice_hidden": True})
        if self.staff_directory is not None:
            # The quote goes out only with a salesperson (VK), who is its contact and signs it (Tim, 02.12.2026).
            if self.staff_directory.lacks_sales_rep(quote.sales_contact[0] if quote.sales_contact else ""):
                raise ConflictError(
                    "VK fehlt: bitte in den Kopfdaten eine Person als VK wählen, sie steht als Kundenbetreuung in der Offerte"
                )
            if quote.sales_contact:
                member = self.staff_directory.member(quote.sales_contact[0])
                quote = quote.model_copy(
                    update={
                        "sales_contact": self.staff_directory.contact_lines(quote.sales_contact[0]),
                        # Already in the quote's language when the translation put it there.
                        "sales_function": quote.sales_function or (member.function if member is not None else ""),
                    }
                )
        if quote.currency != QuoteCurrency.CHF:
            rate = self.exchange_rate(quote.currency) if self.exchange_rate is not None else None
            if not rate:
                raise ConflictError(f"Kein Kurs für {quote.currency}: bitte unter Wechselkurse erfassen")
            quote = _in_currency(quote, rate)
        return self.quote_controller.render_quote_pdf(quote=quote, issue_date=issue_date)

    # A request from a customer of the list (CustomerDirectory.match: the sender's e-mail, mail domain or company) gets the company and
    # address from there where the mail has none, so it is not held back as incomplete for them (Tim, 10.12.2026, R01).
    def _with_known_customer(self, fields: list[ExtractedField], message: str) -> list[ExtractedField]:
        if self.customer_directory is None:
            return fields
        values = {field.key: str(field.value).strip() for field in fields if field.value not in (None, "")}
        sender = _SENDER.search(message)
        email = next((values[key] for key in EMAIL_FIELD_KEYS if values.get(key)), "") or (sender.group(1) if sender else "")
        company = next((values[key] for key in COMPANY_FIELD_KEYS if values.get(key)), "")
        found = self.customer_directory.match(email, company)
        if found is None:
            return fields
        known = {
            **dict.fromkeys(COMPANY_FIELD_KEYS, found.company),
            **dict.fromkeys(STREET_FIELD_KEYS, found.street),
            **dict.fromkeys(POSTAL_CITY_FIELD_KEYS, found.postal_city),
        }
        evidence = f"{LIST_EVIDENCE} {found.number}"
        return [
            field.model_copy(update={"value": known[field.key], "status": FieldStatus.FOUND, "evidence": evidence})
            if field.status in MISSING_STATUSES and known.get(field.key)
            else field
            for field in fields
        ]

    async def _write_follow_up(
        self,
        message: str,
        extracted_fields: list[ExtractedField],
        missing_fields: list[ExtractedField],
        reply_language: ReplyLanguage,
        quote: Quote | None,
        articles: list[str] | None = None,
    ) -> FollowUp:
        follow_up_configuration = await self.follow_up_configuration_database.get_follow_up_configuration()
        questions, notes = (
            self._wishes_for_reply(message, extracted_fields, quote) if quote is not None and not missing_fields else ([], [])
        )
        follow_up_prompt = build_follow_up_prompt(
            configuration=follow_up_configuration,
            message=message,
            extracted_fields=extracted_fields,
            missing_fields=missing_fields,
            reply_language=reply_language,
            quote=quote,
            articles=articles,
            questions=questions,
            notes=notes,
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

    # What the reply with a quote asks the customer (the sizes of a textile) and tells beyond the quote (the earliest delivery date).
    def _wishes_for_reply(self, message: str, fields: list[ExtractedField], quote: Quote) -> tuple[list[str], list[str]]:
        shop = self.quote_controller.onlineshop_controller
        lines = [line for line in quote.lines if line.type == QuoteLineType.PRODUCT and line.product_reference]
        questions, notes = [], []
        if self.quote_controller.sizes_open(fields, lines):
            questions.append(SIZES_QUESTION)
            for line in lines if shop is not None else []:
                prices = shop.size_prices(line.product_reference or "", line.quantity, f"{line.colour} {line.details}")
                if len(prices) > 1:
                    others = ", ".join(size for _, sizes in prices[1:] for size in sizes)
                    questions.append(SIZES_PRICE.format(sizes=", ".join(prices[0][1]), others=others))
                    break
        wish = next((str(field.value) for field in fields if field.key in WISH_DATE_FIELD_KEYS and field.value), "")
        # Only a date the shop shows the customer too, for every article of the request (Tim, 29.12.2026).
        delivery = shop.quote_delivery(quote) if shop is not None and wish else None
        if delivery is not None and delivery.shown and late_wish(wish, _mail_day(message), delivery.time.earliest, date.today()):
            notes.append(LATE_WISH_NOTE.format(wish=wish, earliest=f"{delivery.time.earliest:%d.%m.%Y}"))
        return questions, notes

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
            fields = parse_extraction_result(result=result, fields=extraction_configuration.fields)
            # The variant of a shop link is no colour the customer chose (see LINK_VARIANT).
            return [
                field.model_copy(update={"value": without_link_variants(field.value, [message])})
                if field.key in ARTICLE_NUMBER_FIELD_KEYS and isinstance(field.value, str)
                else field
                for field in fields
            ]
        except (KeyError, TypeError, ValidationError) as e:
            logger.error(f"Error parsing the extraction for configuration {extraction_configuration.id}: {e}")
            raise LLMResponseError(
                f"The model returned an extraction that does not match configuration {extraction_configuration.id}"
            ) from e


# The change that stores the reply mail where the latest one is kept: with the last adjustment, else with the run.
def _with_follow_up(extraction: Extraction, follow_up: FollowUp) -> dict:
    if not extraction.adjustments:
        return {"follow_up": follow_up}
    last_adjustment = extraction.adjustments[-1].model_copy(update={"follow_up": follow_up})
    return {"adjustments": [*extraction.adjustments[:-1], last_adjustment]}


# The quote's prices in another currency: unit price = CHF price / rate (CHF per unit of the currency), to the cent; the line total is
# unit price × quantity, as the PDF shows them.
def _in_currency(quote: Quote, rate: float) -> Quote:
    cent = Decimal("0.01")
    lines = []
    for line in quote.lines:
        unit_price = (Decimal(str(line.unit_price)) / Decimal(str(rate))).quantize(cent, rounding=ROUND_HALF_UP)
        total = (unit_price * Decimal(str(line.quantity))).quantize(cent, rounding=ROUND_HALF_UP)
        lines.append(line.model_copy(update={"unit_price": float(unit_price), "total": float(total)}))
    return quote.model_copy(update={"lines": lines, "total": float(sum(Decimal(str(line.total)) for line in lines))})


def _get_latest_quote(extraction: Extraction) -> Quote:
    latest_quote = get_latest_quote(extraction)
    if latest_quote is None:
        raise MissingQuoteError(f"Extraction {extraction.id} has no quote")
    return latest_quote


def _missing_fields(fields: list[ExtractedField]) -> list[ExtractedField]:
    return [field for field in fields if field.is_required and field.status in MISSING_STATUSES]


# The day of the customer's latest mail in the message, None when it names none.
def _mail_day(message: str) -> date | None:
    days = _MAIL_DAY.findall(message)
    try:
        return date.fromisoformat(days[-1]) if days else None
    except ValueError:
        return None


# What the mail is (field «art_der_nachricht»); without the field in the configuration every mail is a request for a quote.
def _is_kind(fields: list[ExtractedField], kinds: tuple[str, ...]) -> bool:
    return any(field.key in MESSAGE_KIND_FIELD_KEYS and field.value in kinds for field in fields)


# The request names everything but a quantity («ca. 100» is partial: the follow-up still asks, unless a budget sets the quantity).
def _only_quantity_missing(missing_fields: list[ExtractedField], budget_given: bool = False) -> bool:
    statuses = MISSING_STATUSES if budget_given else {FieldStatus.MISSING}
    return len(missing_fields) == 1 and missing_fields[0].key == QUANTITY_FIELD and missing_fields[0].status in statuses
