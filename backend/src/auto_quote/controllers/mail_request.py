import asyncio
import json
import mimetypes
import re
from datetime import date
from enum import StrEnum
from pathlib import Path

from loguru import logger
from pydantic import BaseModel

from auto_quote.controllers.extraction import ExtractionController
from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.controllers.staff_directory import StaffDirectory, StaffMember
from auto_quote.controllers.translation import TranslationController
from auto_quote.documents.reader.document_reader import DocumentReader, DocumentType
from auto_quote.errors import ConflictError, LLMResponseError, NotFoundError
from auto_quote.llm.llm import LLM, LLMMessage, LLMRole
from auto_quote.mail.addresses import is_own_address
from auto_quote.mail.attachments import classify_by_rule, read_attachment_text, safe_file_name
from auto_quote.mail.logo_colours import count_logo_colours, logo_colours_line
from auto_quote.mail.logo_links import download_logo, find_logo_links
from auto_quote.mail.reader import IncomingMail, MailReadError, read_mail
from auto_quote.mail.sample_order import SampleOrderTemplateError, SampleRow, fill_sample_order
from auto_quote.mail.writer import OutgoingAttachment, build_draft_eml, reply_subject, split_subject
from auto_quote.models.extraction import (
    Extraction,
    ExtractionDatabase,
    ExtractionInput,
    FollowUpType,
    ReplyLanguage,
    SalesAnswer,
    get_latest_follow_up,
    get_latest_quote,
)
from auto_quote.models.quote import QuoteLanguage, QuoteLineType
from auto_quote.models.quote_draft import DraftPosition, PositionSource
from auto_quote.models.received_mail import AttachmentCategory, CategorySource, ReceivedAttachment, ReceivedMail
from auto_quote.utils.follow_up_prompt import remove_placeholder_lines
from auto_quote.utils.ids import generate_id
from auto_quote.utils.json_schema import build_strict_object
from auto_quote.utils.time import get_current_timestamp


# Only these attachments go to the model as text; logos and irrelevant files are listed but not sent.
TEXT_CATEGORIES = {AttachmentCategory.REQUEST, AttachmentCategory.PRODUCT}
CATEGORY_LABELS = {
    AttachmentCategory.REQUEST: "Anfrage",
    AttachmentCategory.PRODUCT: "Produktinfo",
    AttachmentCategory.LOGO: "Logo",
    AttachmentCategory.IRRELEVANT: "irrelevant",
}
MAX_ATTACHMENT_CHARS = 8_000
MAX_EXCERPT_CHARS = 800
MAX_BODY_EXCERPT_CHARS = 1_500
CLASSIFICATION_SCHEMA_NAME = "attachment_categories"
CLASSIFICATION_SYSTEM_PROMPT = (
    "You sort the attachments of a customer mail to a Swiss promotional products company (bb trading). "
    "Categories: request (the request itself, e.g. an order form or letter), product (information on a product the customer wants: "
    "data sheet, product picture, supplier offer, price list), logo (the customer's logo or artwork to print), irrelevant (signature "
    "images, disclaimers, terms, old documents not about this request). Give a short German reason for each."
)
EML_MEDIA_TYPE = "message/rfc822"
# The graphic designers of the staff list: area or function names graphics (Tim, 10.12.2026: the request for layout proposals goes to
# one of them).
GRAPHICS_WORDS = ("graphic", "grafik")
# A customer asking for samples (Tim, 14.12.2026): «Muster», «Musteranfrage», «sample», «échantillon», «campione»; not a placeholder
# name such as «Frau Muster» or «Muster AG».
SAMPLE_WORDS = re.compile(
    r"(?<!frau )(?<!herr )(?<!max )\b(muster|mustern|musteranfrage|musterbestellung|musterexemplare?|samples?|échantillons?|campion[ei])\b"
    r"(?!-)(?! ag\b)(?! gmbh\b)",
    re.IGNORECASE,
)
SAMPLE_LINK = re.compile(r"https?://[^\s<>\"']+")
SAMPLE_SOURCES = (PositionSource.SHOP, PositionSource.CATALOGUE, PositionSource.URL, PositionSource.SUPPLIER_OFFER)
# Without a colour of the position the store sends any colour (as the template's example has it).
SAMPLE_ANY_COLOUR = "Egal"
SAMPLE_MARK = "x"
# One sample of each article unless the customer names a number (Tim, 14.12.2026: «pro zeile 1 per default»).
SAMPLE_DEFAULT_QUANTITY = "1"
# «je 2 Muster», «3 Musterexemplare», «2 Stück als Muster», «2 samples».
SAMPLE_QUANTITY = re.compile(
    r"\b(\d{1,3})\s*(?:stk\.?|stück|exemplare?|x)?\s*(?:als\s+)?(?:muster|musterexemplare?|samples?|échantillons?|campion[ei])\b",
    re.IGNORECASE,
)
# The customer needs the samples quickly: express; otherwise at once (Tim, 14.12.2026: «per default sofort und wenn der kunde es
# dringend braucht express»). Collected («Sammler») is the salesperson's choice when there is time.
SAMPLE_URGENT_WORDS = re.compile(
    r"\b(dringend\w*|eilig\w*|asap|so schnell wie möglich|schnellstmöglich|express|bis morgen|urgent\w*|au plus vite|urgente)\b",
    re.IGNORECASE,
)


class SampleShipping(StrEnum):
    COLLECTOR = "collector"
    IMMEDIATE = "immediate"
    EXPRESS = "express"


GRAPHICS_FILE = "grafik.json"
GRAPHIC_REQUEST_STANDARD = (
    "Standardanfrage: bitte je Artikel einen Layoutvorschlag mit dem Logo aus dem Anhang, in der üblichen Platzierung und Grösse "
    "für die genannte Veredelung."
)
PDF_MEDIA_TYPE = "application/pdf"
# The reply mail in the language of the quote: name of the attached PDF, subject when the request had none, reply prefix.
QUOTE_FILE_NAMES = {
    QuoteLanguage.GERMAN: "Offerte",
    QuoteLanguage.ENGLISH: "Quote",
    QuoteLanguage.FRENCH: "Offre",
    QuoteLanguage.ITALIAN: "Offerta",
}
FALLBACK_SUBJECTS = {
    QuoteLanguage.GERMAN: "Ihre Anfrage",
    QuoteLanguage.ENGLISH: "Your enquiry",
    QuoteLanguage.FRENCH: "Votre demande",
    QuoteLanguage.ITALIAN: "La vostra richiesta",
}
REPLY_PREFIXES = {
    QuoteLanguage.GERMAN: "AW: ",
    QuoteLanguage.ENGLISH: "RE: ",
    QuoteLanguage.FRENCH: "RE: ",
    QuoteLanguage.ITALIAN: "R: ",
}


class MailRequestController:
    """Starts and continues a run from customer mails as Outlook saves them (.msg) or as .eml: the mail text and the readable request
    and product attachments become the message the details are read from. The attachments are stored in the data folder and sorted
    into request, product, logo or irrelevant, first by rules, then by the model; the salesperson can change the category. A further
    mail (the customer's answer) continues the same run. The reply to the customer comes back as an .eml draft for Outlook."""

    def __init__(
        self,
        extraction_controller: ExtractionController,
        extraction_database: ExtractionDatabase,
        llm: LLM,
        requests_folder: Path,
        document_readers: dict[DocumentType, DocumentReader],
        # Mail domains of the company itself (see QuoteTemplate.own_mail_domains).
        own_mail_domains: list[str] | None = None,
        # Writes the reply in the language of the quote (see TranslationController); None leaves it as the model wrote it.
        translation_controller: TranslationController | None = None,
        # bb's staff list: the graphic designers a request for layout proposals can go to; None: no such request.
        staff_directory: StaffDirectory | None = None,
        # The sample store's mail template (.eml, local only); None or a missing file: no sample order.
        sample_order_template: Path | None = None,
        # The shop's master data for the supplier number of a sample; None: the article number's prefix.
        onlineshop_controller: OnlineshopController | None = None,
    ):
        self.extraction_controller = extraction_controller
        self.translation_controller = translation_controller
        self.extraction_database = extraction_database
        self.llm = llm
        self.requests_folder = requests_folder
        self.document_readers = document_readers
        self.own_mail_domains = own_mail_domains or []
        self.staff_directory = staff_directory
        self.sample_order_template = sample_order_template
        self.onlineshop_controller = onlineshop_controller

    async def create_from_mail(self, file_name: str, data: bytes, reply_language: ReplyLanguage) -> Extraction:
        mail = await self._receive(file_name, data)
        extraction = await self.extraction_controller.create_extraction(
            ExtractionInput(message=self._compose_message([mail]), reply_language=reply_language)
        )
        return await self.extraction_database.save_extraction(extraction.model_copy(update={"mails": [mail]}))

    async def add_mail(self, extraction_id: str, file_name: str, data: bytes) -> Extraction:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        mail = await self._receive(file_name, data)
        # A mail of another customer belongs to a quote of its own (Tim, 10.12.2026: one request had landed in the run of another).
        if not self._same_customer(extraction.mails, mail):
            raise ConflictError(
                f"Die Mail von {mail.sender_email} gehört nicht zu dieser Anfrage (anderer Absender). Bitte für sie eine neue Offerte starten."
            )
        mails = [*self._mails_of(extraction), mail]
        extraction = extraction.model_copy(update={"mails": mails})
        return await self.extraction_controller.continue_extraction(extraction, self._compose_message(mails, extraction.sales_answers))

    # Only the category changes; reading the details again with it is a separate step (reextract), as it costs a model call.
    async def update_attachment(self, extraction_id: str, attachment_id: str, category: AttachmentCategory) -> Extraction:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        mails = []
        found = False
        for mail in extraction.mails:
            attachments = []
            for attachment in mail.attachments:
                if attachment.id == attachment_id:
                    found = True
                    attachment = attachment.model_copy(
                        update={"category": category, "category_source": CategorySource.SALESPERSON, "reason": "vom Verkauf gesetzt"}
                    )
                attachments.append(attachment)
            mails.append(mail.model_copy(update={"attachments": attachments}))
        if not found:
            raise NotFoundError("Attachment", attachment_id)
        return await self.extraction_database.save_extraction(extraction.model_copy(update={"mails": mails}))

    async def reextract(self, extraction_id: str) -> Extraction:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        if not extraction.mails:
            raise ConflictError(f"Extraction {extraction_id} was not made from a mail")
        return await self.extraction_controller.continue_extraction(
            extraction, self._compose_message(extraction.mails, extraction.sales_answers)
        )

    # Missing details answered by the salesperson (e.g. the sizes after a call): the run goes on as with a further customer mail.
    async def answer(self, extraction_id: str, answers: list[SalesAnswer]) -> Extraction:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        given = [answer for answer in answers if answer.value.strip()]
        if not given:
            raise ConflictError("No answer given")
        keys = {answer.key for answer in given}
        sales_answers = [*(answer for answer in extraction.sales_answers if answer.key not in keys), *given]
        extraction = extraction.model_copy(update={"sales_answers": sales_answers})
        if extraction.mails:
            message = self._compose_message(extraction.mails, sales_answers)
        else:
            message = extraction.message.split(SALES_ANSWERS_HEADING)[0].rstrip() + "\n\n" + _sales_answers_text(sales_answers)
        return await self.extraction_controller.continue_extraction(extraction, message)

    async def get_attachment(self, extraction_id: str, attachment_id: str) -> tuple[ReceivedAttachment, bytes]:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        for mail in extraction.mails:
            for attachment in mail.attachments:
                if attachment.id == attachment_id:
                    return attachment, self._attachment_path(mail, attachment).read_bytes()
        raise NotFoundError("Attachment", attachment_id)

    # The reply to the customer as an Outlook draft: to the customer of the draft or the sender of the mail, as an answer to the last
    # mail, with the quote PDF attached when the reply is the quote.
    async def build_follow_up_eml(self, extraction_id: str) -> tuple[str, bytes]:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        follow_up = get_latest_follow_up(extraction)
        text = remove_placeholder_lines(follow_up.email)
        if self.translation_controller is not None:
            text = await self.translation_controller.mail_for_output(extraction, text)
        subject, body = split_subject(text)
        last_mail = extraction.mails[-1] if extraction.mails else None
        # The first mail from outside the company; a mail a salesperson forwarded or typed in has no customer sender.
        customer_mail = next((mail for mail in extraction.mails if not self._is_own(mail.sender_email)), None)
        draft = extraction.draft
        to_email = (draft.customer.email if draft is not None else "") or (customer_mail.sender_email if customer_mail else "")
        to_name = (draft.customer.contact if draft is not None else "") or (customer_mail.sender_name if customer_mail else "")
        attachments = []
        quote = get_latest_quote(extraction)
        language = quote.language if quote is not None else QuoteLanguage.GERMAN
        if follow_up.type == FollowUpType.QUOTE and quote is not None:
            pdf = await self.extraction_controller.render_quote_pdf(extraction_id)
            kind = QUOTE_FILE_NAMES[language]
            name = f"{kind}_{quote.number}.pdf" if quote.number else f"{kind}.pdf"
            attachments.append(OutgoingAttachment(file_name=name, content_type=PDF_MEDIA_TYPE, data=pdf))
        eml = build_draft_eml(
            to_name=to_name,
            to_email=to_email,
            subject=reply_subject(
                last_mail.subject if last_mail else "",
                fallback=subject or FALLBACK_SUBJECTS[language],
                prefix=REPLY_PREFIXES[language],
            ),
            body=body,
            attachments=attachments,
            in_reply_to=last_mail.message_id if last_mail else "",
        )
        kind = "Offerte" if follow_up.type == FollowUpType.QUOTE else "Rueckfrage"
        number = f"_{quote.number}" if quote is not None and quote.number else ""
        return f"{kind}{number}_{date.today():%Y-%m-%d}.eml", eml

    # Everyone of the graphics team, or only the short signs a local file lists (staff folder, grafik.json: {"kuerzel": [...]}).
    def graphic_designers(self) -> list[StaffMember]:
        members = self.staff_directory.members() if self.staff_directory is not None else []
        chosen = self._chosen_designers()
        if chosen:
            order = {code: index for index, code in enumerate(chosen)}
            return sorted((member for member in members if member.code in order and member.email), key=lambda member: order[member.code])
        return [
            member
            for member in members
            if member.email and any(word in f"{member.area} {member.function}".casefold() for word in GRAPHICS_WORDS)
        ]

    # The request for layout proposals to a graphic designer as an Outlook draft (Tim, 10.12.2026): customer, quote number, the articles
    # with quantity, colour and finishing, and either the customer's own words (the request mail) or the standard request; the logos of
    # the run are attached.
    async def build_graphic_request_eml(self, extraction_id: str, designer_code: str, standard: bool) -> tuple[str, bytes]:
        designer = next((member for member in self.graphic_designers() if member.code == designer_code), None)
        if designer is None:
            raise NotFoundError("Graphic designer", designer_code)
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        draft = extraction.draft
        customer = draft.customer if draft is not None else None
        company = (customer.company if customer is not None else "") or (draft.customer_name if draft is not None else "")
        number = draft.number if draft is not None else ""
        lines = [f"Hallo {designer.name.split()[0]}", ""]
        about = ", ".join(
            part for part in (company, f"Kunde {customer.number}" if customer is not None and customer.number else "") if part
        )
        lines.append(f"Bitte erstelle Layoutvorschläge für {about or 'diese Anfrage'}" + (f", Offerte {number}." if number else "."))
        articles = [
            position
            for position in (draft.positions if draft is not None else [])
            if position.type == QuoteLineType.PRODUCT and not position.closing
        ]
        if articles:
            lines += ["", "Artikel:"]
            for position in articles:
                title = position.description.strip().splitlines()[0] if position.description.strip() else ""
                parts = [f"{position.quantity:g} {position.unit or 'Stk.'} {title}".strip()]
                parts += [f"Art.-Nr. {position.product_reference}"] if position.product_reference else []
                parts += [f"Farbe {position.color}"] if position.color else []
                # The finishing as the quote names it («Veredelung: Tampondruck, auf Rückseite, …»), not the internal code.
                finishing = next((line.strip() for line in position.details.splitlines() if line.strip().startswith("Veredelung")), "")
                parts += [finishing] if finishing else []
                lines.append("- " + ", ".join(parts))
        customer_mail = next((mail for mail in extraction.mails if not self._is_own(mail.sender_email)), None)
        if standard or customer_mail is None:
            lines += ["", GRAPHIC_REQUEST_STANDARD]
        else:
            lines += ["", "Wünsche des Kunden aus der Anfrage:", ""]
            lines += [f"> {line}" if line.strip() else ">" for line in customer_mail.body.strip().splitlines()]
        logos = [
            (mail, attachment)
            for mail in extraction.mails
            for attachment in mail.attachments
            if attachment.category == AttachmentCategory.LOGO
        ]
        attachments = [
            OutgoingAttachment(
                file_name=attachment.file_name,
                content_type=attachment.content_type or "application/octet-stream",
                data=self._attachment_path(mail, attachment).read_bytes(),
            )
            for mail, attachment in logos
            if self._attachment_path(mail, attachment).is_file()
        ]
        lines += [
            "",
            f"Logos im Anhang: {', '.join(item.file_name for item in attachments)}." if attachments else "Kein Logo in der Anfrage.",
        ]
        lines += ["", "Danke und Gruss"]
        subject = "Layoutvorschlag " + " · ".join(part for part in (company, f"Offerte {number}" if number else "") if part)
        eml = build_draft_eml(
            to_name=designer.name, to_email=designer.email, subject=subject.strip(), body="\n".join(lines) + "\n", attachments=attachments
        )
        return f"Layoutvorschlag{f'_{number}' if number else ''}_{date.today():%Y-%m-%d}.eml", eml

    # Whether the customer asks for samples, and the rows the sample order would have (Tim, 14.12.2026).
    async def sample_request(self, extraction_id: str) -> SampleRequest:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        texts = [f"{mail.subject}\n{mail.body}" for mail in extraction.mails if not self._is_own(mail.sender_email)]
        found = next((match.group(0) for text in texts if (match := SAMPLE_WORDS.search(text))), "")
        urgent = next((match.group(0) for text in texts if (match := SAMPLE_URGENT_WORDS.search(text))), "")
        return SampleRequest(
            requested=bool(found),
            reason=f"«{found}» in der Kundenmail" if found else "",
            shipping=SampleShipping.EXPRESS if urgent else SampleShipping.IMMEDIATE,
            shipping_reason=f"«{urgent}» in der Kundenmail" if urgent else "",
            rows=self._sample_rows(extraction),
            template_found=self.sample_order_template is not None and self.sample_order_template.is_file(),
        )

    # The sample order to the sample store as an Outlook draft: filled with the articles of the quote, or the empty template for the
    # salesperson to fill in.
    # The way of sending is marked with «x» in its column; quantities replace the rows' numbers in their order (the salesperson's input).
    async def build_sample_order_eml(
        self,
        extraction_id: str,
        filled: bool,
        shipping: SampleShipping = SampleShipping.IMMEDIATE,
        quantities: list[str] | None = None,
    ) -> tuple[str, bytes]:
        if self.sample_order_template is None or not self.sample_order_template.is_file():
            raise NotFoundError("Sample order template", "musterbestellung.eml")
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        draft = extraction.draft
        rows = [_shipped(row, shipping) for row in self._sample_rows(extraction)] if filled else []
        for index, quantity in enumerate((quantities or [])[: len(rows)]):
            if quantity.strip():
                rows[index] = rows[index].model_copy(update={"quantity": quantity.strip()})
        company = ((draft.customer.company or draft.customer_name) if draft is not None else "").strip()
        number = draft.number if draft is not None else ""
        subject = "Musterbestellung " + " · ".join(part for part in (company, f"Offerte {number}" if number else "") if part)
        try:
            eml = fill_sample_order(self.sample_order_template.read_bytes(), rows, subject.strip())
        except SampleOrderTemplateError as e:
            raise ConflictError(str(e)) from e
        return f"Musterbestellung{f'_{number}' if number else ''}_{date.today():%Y-%m-%d}.eml", eml

    def _sample_rows(self, extraction: Extraction) -> list[SampleRow]:
        draft = extraction.draft
        if draft is None:
            return []
        links = [link.rstrip(".,;)>") for mail in extraction.mails for link in SAMPLE_LINK.findall(mail.body)]
        # The salesperson of the quote's header, as the customer master has it: the sample order and the quote always name the same
        # person (Tim, 14.12.2026): the staff code when the staff list knows the name, else the header's text as it stands.
        staff = self._staff_code(draft.header.sales_rep) or draft.header.sales_rep.strip()
        reference = draft.customer.number or draft.number
        texts = [mail.body for mail in extraction.mails if not self._is_own(mail.sender_email)]
        quantity = next((match.group(1) for text in texts if (match := SAMPLE_QUANTITY.search(text))), SAMPLE_DEFAULT_QUANTITY)
        return [
            SampleRow(
                supplier=self._sample_supplier(position),
                quantity=quantity,
                link=self._sample_link(position, links),
                colour=position.color or SAMPLE_ANY_COLOUR,
                staff=staff,
                reference=reference,
            )
            for position in draft.positions
            if position.type == QuoteLineType.PRODUCT
            and not position.closing
            and not position.ancillary_for
            and position.source in SAMPLE_SOURCES
            and (position.product_reference or position.supplier_article is not None)
        ]

    def _sample_supplier(self, position: DraftPosition) -> str:
        if position.supplier_article is not None and position.supplier_article.supplier_number:
            return position.supplier_article.supplier_number
        reference = (position.product_reference or "").strip()
        article = self.onlineshop_controller.find_article(reference) if self.onlineshop_controller is not None and reference else None
        if article is not None and article.erp_supplier_number:
            return article.erp_supplier_number
        return reference.split("_")[0] if "_" in reference else ""

    # The customer's own link to the article (shop links carry the number as «140-00343» or «variant=140_00344»), else the article's
    # shop page, else the maker's page of a supplier article.
    def _sample_link(self, position: DraftPosition, links: list[str]) -> str:
        reference = (position.product_reference or "").strip()
        if reference:
            forms = {reference, reference.replace("_", "-")}
            found = next((link for link in links if any(form in link for form in forms)), "")
            if found:
                return found
            shop_link = self.onlineshop_controller.product_link(reference, position.color) if self.onlineshop_controller is not None else ""
            if shop_link:
                return shop_link
        return position.supplier_article.url if position.supplier_article is not None else ""

    def _staff_code(self, name: str) -> str:
        if not name.strip() or self.staff_directory is None:
            return ""
        wanted = name.strip().casefold()
        return next(
            (member.code for member in self.staff_directory.members() if wanted in (member.name.casefold(), member.code.casefold())), ""
        )

    async def _receive(self, file_name: str, data: bytes) -> ReceivedMail:
        try:
            incoming = read_mail(file_name, data)
        except MailReadError as e:
            raise ConflictError(str(e)) from e
        mail_id = generate_id()
        folder = self.requests_folder / mail_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"original{Path(file_name).suffix.lower()}").write_bytes(data)
        attachments = []
        texts: dict[str, str | None] = {}
        for index, incoming_attachment in enumerate(incoming.attachments):
            attachment_id = generate_id()
            stored_name = f"{index + 1:02d}_{safe_file_name(incoming_attachment.file_name)}"
            (folder / stored_name).write_bytes(incoming_attachment.data)
            text = read_attachment_text(incoming_attachment.file_name, incoming_attachment.data, self.document_readers)
            texts[attachment_id] = text
            rule = classify_by_rule(incoming_attachment.file_name, len(incoming_attachment.data), incoming_attachment.inline)
            attachments.append(
                ReceivedAttachment(
                    id=attachment_id,
                    file_name=incoming_attachment.file_name,
                    content_type=incoming_attachment.content_type or mimetypes.guess_type(incoming_attachment.file_name)[0] or "",
                    size=len(incoming_attachment.data),
                    inline=incoming_attachment.inline,
                    category=rule[0] if rule else AttachmentCategory.PRODUCT,
                    category_source=CategorySource.RULE if rule else CategorySource.MODEL,
                    reason=rule[1] if rule else "",
                    has_text=bool(text),
                    stored_name=stored_name,
                )
            )
        attachments += await self._linked_logos(incoming, folder, len(attachments), {item.file_name for item in attachments})
        attachments = await self._classify(incoming, attachments, texts)
        return ReceivedMail(
            id=mail_id,
            file_name=file_name,
            subject=incoming.subject,
            sender_name=incoming.sender_name,
            sender_email=incoming.sender_email,
            recipients=incoming.recipients,
            sent_at=incoming.sent_at.isoformat() if incoming.sent_at else "",
            body=incoming.body,
            message_id=incoming.message_id,
            attachments=attachments,
            create_timestamp=get_current_timestamp(),
        )

    # Logos the customer only links in the mail, fetched and kept like attached logos (see mail/logo_links.py); no model call.
    async def _linked_logos(self, incoming: IncomingMail, folder: Path, count: int, names: set[str]) -> list[ReceivedAttachment]:
        logos = []
        for url in find_logo_links(incoming.body):
            fetched = await asyncio.to_thread(download_logo, url)
            if fetched is None or fetched[0] in names:
                continue
            file_name, data = fetched
            names.add(file_name)
            stored_name = f"{count + len(logos) + 1:02d}_{safe_file_name(file_name)}"
            (folder / stored_name).write_bytes(data)
            logos.append(
                ReceivedAttachment(
                    id=generate_id(),
                    file_name=file_name,
                    content_type=mimetypes.guess_type(file_name)[0] or "",
                    size=len(data),
                    category=AttachmentCategory.LOGO,
                    category_source=CategorySource.RULE,
                    reason=f"Logo aus dem Link in der Mail: {url}",
                    stored_name=stored_name,
                )
            )
        return logos

    # One model call for all attachments the rules left open; their names, types and the start of their text go along. Without an
    # answer they stay "product", so their text is still read.
    async def _classify(
        self, incoming: IncomingMail, attachments: list[ReceivedAttachment], texts: dict[str, str | None]
    ) -> list[ReceivedAttachment]:
        open_attachments = [attachment for attachment in attachments if attachment.category_source == CategorySource.MODEL]
        if not open_attachments:
            return attachments
        listing = "\n\n".join(
            f"id: {attachment.id}\nname: {attachment.file_name}\ntype: {attachment.content_type}\nsize: {attachment.size // 1024} KB\n"
            f"text: {(texts.get(attachment.id) or '(no readable text)')[:MAX_EXCERPT_CHARS]}"
            for attachment in open_attachments
        )
        prompt = (
            f"Mail subject: {incoming.subject}\nMail text:\n{incoming.body[:MAX_BODY_EXCERPT_CHARS]}\n\nAttachments to sort:\n\n{listing}"
        )
        item_schema = build_strict_object(
            properties={
                "id": {"type": "string"},
                "category": {"type": "string", "enum": [category.value for category in AttachmentCategory]},
                "reason": {"type": "string"},
            }
        )
        schema = build_strict_object(properties={"attachments": {"type": "array", "items": item_schema}})
        try:
            result = await self.llm.generate_json(
                messages=[
                    LLMMessage(role=LLMRole.SYSTEM, content=CLASSIFICATION_SYSTEM_PROMPT),
                    LLMMessage(role=LLMRole.USER, content=prompt),
                ],
                json_schema=schema,
                schema_name=CLASSIFICATION_SCHEMA_NAME,
            )
            answers = {item["id"]: item for item in result.get("attachments", []) if isinstance(item, dict)}
        except (LLMResponseError, KeyError, TypeError) as e:
            logger.warning(f"The attachments could not be sorted by the model: {e}")
            answers = {}
        sorted_attachments = []
        for attachment in attachments:
            answer = answers.get(attachment.id)
            if attachment.category_source == CategorySource.MODEL:
                if answer is not None and answer.get("category") in set(AttachmentCategory):
                    attachment = attachment.model_copy(
                        update={"category": AttachmentCategory(answer["category"]), "reason": str(answer.get("reason", ""))}
                    )
                else:
                    attachment = attachment.model_copy(update={"reason": "nicht eingeordnet, bitte prüfen"})
            sorted_attachments.append(attachment)
        return sorted_attachments

    # The message the details are read from: every mail with its sender, subject and text, followed by the readable text of its request
    # and product attachments.
    def _compose_message(self, mails: list[ReceivedMail], sales_answers: list[SalesAnswer] | None = None) -> str:
        parts = []
        for index, mail in enumerate(mails):
            heading = "Anfrage des Kunden" if index == 0 else "Weitere Mail des Kunden"
            if self._is_own(mail.sender_email):
                sender = "eigene Adresse (weitergeleitet oder vom Verkauf erfasst), der Kunde steht im Text"
            else:
                sender = f"{mail.sender_name} <{mail.sender_email}>" if mail.sender_name else mail.sender_email
            lines = [
                f"=== {heading}{f' vom {mail.sent_at[:10]}' if mail.sent_at else ''} ===",
                f"Von: {sender}",
                f"Betreff: {mail.subject}",
                "",
                mail.body,
            ]
            for attachment in mail.attachments:
                if attachment.category not in TEXT_CATEGORIES or not attachment.has_text:
                    continue
                data = self._attachment_path(mail, attachment).read_bytes()
                text = read_attachment_text(attachment.file_name, data, self.document_readers) or ""
                if len(text) > MAX_ATTACHMENT_CHARS:
                    text = text[:MAX_ATTACHMENT_CHARS] + "\n[… gekürzt]"
                lines += ["", f"--- Anhang «{attachment.file_name}» ({CATEGORY_LABELS[attachment.category]}) ---", text]
            # The print colours of each logo picture, so the quote takes a print with that many colours (Tim, 10.12.2026).
            logo_lines = []
            for attachment in mail.attachments:
                if attachment.category != AttachmentCategory.LOGO:
                    continue
                path = self._attachment_path(mail, attachment)
                colours = count_logo_colours(attachment.file_name, path.read_bytes()) if path.is_file() else None
                if colours is not None:
                    logo_lines.append(logo_colours_line(attachment.file_name, colours))
            if logo_lines:
                lines += ["", "--- Logos im Anhang ---", *logo_lines]
            parts.append("\n".join(lines).strip())
        if sales_answers:
            parts.append(_sales_answers_text(sales_answers))
        return "\n\n".join(parts)

    def _chosen_designers(self) -> list[str]:
        file = self.staff_directory.folder / GRAPHICS_FILE if self.staff_directory is not None else None
        if file is None or not file.is_file():
            return []
        try:
            return [str(code) for code in json.loads(file.read_text(encoding="utf-8")).get("kuerzel", [])]
        except (ValueError, AttributeError) as e:
            logger.warning(f"{file.name} could not be read: {e}")
            return []

    def _is_own(self, email: str) -> bool:
        return is_own_address(email, self.own_mail_domains)

    # Whether a further mail comes from the customer of the run: own mails (forwarded or typed in) and mails without a sender always
    # fit, a customer mail fits when the run has no customer mail yet or one from the same mail domain (a colleague of the customer).
    def _same_customer(self, mails: list[ReceivedMail], mail: ReceivedMail) -> bool:
        domain = _mail_domain(mail.sender_email)
        if not domain or self._is_own(mail.sender_email):
            return True
        domains = {_mail_domain(other.sender_email) for other in mails if not self._is_own(other.sender_email)} - {""}
        return not domains or domain in domains

    def _attachment_path(self, mail: ReceivedMail, attachment: ReceivedAttachment) -> Path:
        return self.requests_folder / mail.id / attachment.stored_name

    @staticmethod
    def _mails_of(extraction: Extraction) -> list[ReceivedMail]:
        return list(extraction.mails)


SALES_ANSWERS_HEADING = "=== Angaben des Verkaufs"


def _mail_domain(email: str) -> str:
    return email.rpartition("@")[2].strip().lower()


def _sales_answers_text(answers: list[SalesAnswer]) -> str:
    lines = [f"{SALES_ANSWERS_HEADING} (vom Kunden telefonisch oder mündlich erhalten, gelten wie eine Antwort des Kunden) ==="]
    lines += [f"{answer.label}: {answer.value.strip()}" for answer in answers]
    return "\n".join(lines)


class SampleRequest(BaseModel):
    requested: bool
    # Why the tool thinks the customer asks for samples, e.g. «Muster» in the customer mail.
    reason: str = ""
    # The way of sending the tool suggests, and why (e.g. «dringend» in the customer mail).
    shipping: SampleShipping = SampleShipping.IMMEDIATE
    shipping_reason: str = ""
    rows: list[SampleRow] = []
    template_found: bool = False


def _shipped(row: SampleRow, shipping: SampleShipping) -> SampleRow:
    column = {SampleShipping.COLLECTOR: "collector", SampleShipping.IMMEDIATE: "immediate", SampleShipping.EXPRESS: "express"}[shipping]
    return row.model_copy(update={column: SAMPLE_MARK})
