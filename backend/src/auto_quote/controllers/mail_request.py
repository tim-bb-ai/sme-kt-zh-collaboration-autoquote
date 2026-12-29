import asyncio
import json
import mimetypes
import re
from datetime import date
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlparse

from loguru import logger
from pydantic import BaseModel

from auto_quote.controllers.extraction import ARTICLE_FIELD, ExtractionController
from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.controllers.quote_draft import COLOUR_FIELD_KEYS
from auto_quote.controllers.staff_directory import StaffDirectory, StaffMember
from auto_quote.controllers.translation import TranslationController, mail_language
from auto_quote.documents.reader.document_reader import DocumentReader, DocumentType
from auto_quote.errors import ConflictError, LLMResponseError, NotFoundError
from auto_quote.llm.llm import LLM, LLMMessage, LLMRole
from auto_quote.mail.addresses import is_no_reply_address, is_own_address
from auto_quote.mail.attachments import SMALL_IMAGE_BYTES, classify_by_rule, is_image, read_attachment_text, safe_file_name
from auto_quote.mail.logo_colours import count_logo_colours, logo_colours_line
from auto_quote.mail.logo_links import download_logo, find_logo_links
from auto_quote.mail.logo_size import logos_unfit_for_print, measured_logo, with_print_data_note
from auto_quote.mail.placeholders import person_details
from auto_quote.mail.reader import IncomingMail, MailReadError, read_mail
from auto_quote.mail.reply import Signature, build_reply_eml, signature_from_lines, signature_from_mail, signature_from_template
from auto_quote.mail.sample_order import SampleOrderTemplateError, SampleRow, fill_sample_order
from auto_quote.mail.writer import OutgoingAttachment, reply_subject, split_subject
from auto_quote.models.extraction import (
    Extraction,
    ExtractionDatabase,
    ExtractionInput,
    FollowUpType,
    ReplyLanguage,
    SalesAnswer,
    get_latest_quote,
)
from auto_quote.models.quote import QuoteLanguage, QuoteLineType
from auto_quote.models.quote_draft import DraftPosition, PositionSource, QuoteDraft
from auto_quote.models.received_mail import AttachmentCategory, CategorySource, ReceivedAttachment, ReceivedMail
from auto_quote.utils.finishing_text import finishing_lines
from auto_quote.utils.follow_up_prompt import remove_placeholder_lines
from auto_quote.utils.ids import generate_id
from auto_quote.utils.json_schema import build_strict_object
from auto_quote.utils.layout_project import (
    LayoutArticle,
    LayoutTemplateError,
    fill_layout_template,
    per_article,
    project_name,
    read_layout_template,
    spot_colours,
)
from auto_quote.utils.picture_prompt import RequestPicture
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
NO_REPLY = "Zu dieser Mail gibt es keine Antwort, der Grund steht links unter «Zu prüfen». Mit einer Position in der Offerte schreibt das Tool eine."
# File name (without extension) of the company's signature in the signatures folder, for people without one of their own.
SIGNATURE_TEMPLATE = "vorlage"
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


# The order as the salesperson checked it in the dialog: every field of the samples can be changed there (Tim, 21.12.2026). rows None:
# the samples as the tool fills them in.
class SampleOrderInput(BaseModel):
    filled: bool = True
    shipping: SampleShipping = SampleShipping.IMMEDIATE
    rows: list[SampleRow] | None = None


# The project for layout proposals: what its name and the quoted request may be long, and where the colours and the date stand.
MAX_PROJECT_NAME = 80
MAX_LAYOUT_REQUEST_CHARS = 2_500
WISH_DATE_FIELD = "wunschtermin"
COLOUR_LINE_PREFIXES = ("Farben:", "Farbe:")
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
        # bb's staff list: the salespeople and the graphic designers who make the layout proposals.
        staff_directory: StaffDirectory | None = None,
        # The sample store's mail template (.eml, local only); None or a missing file: no sample order.
        sample_order_template: Path | None = None,
        # The shop's master data for the supplier number of a sample; None: the article number's prefix.
        onlineshop_controller: OnlineshopController | None = None,
        # The salespeople's Outlook signatures (local only): «<short sign>.eml» or «.msg», an empty mail with the signature. Without
        # one, the reply is signed with the person's lines of the staff list.
        signatures_folder: Path | None = None,
        # The template of the project for layout proposals (JSON, local only); None or a missing file: no such project.
        layout_template: Path | None = None,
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
        self.signatures_folder = signatures_folder
        self.layout_template = layout_template

    # created_by is the person who starts the run (see UserProfileController); their quote gets them as VK.
    async def create_from_mail(self, file_name: str, data: bytes, reply_language: ReplyLanguage, created_by: str = "") -> Extraction:
        mail = await self._receive(file_name, data)
        extraction = await self.extraction_controller.create_extraction(
            ExtractionInput(message=await asyncio.to_thread(self._compose_message, [mail]), reply_language=reply_language),
            self._pictures([mail]),
        )
        return await self.extraction_database.save_extraction(extraction.model_copy(update={"mails": [mail], "created_by": created_by}))

    # No model call: there is nothing to read. A customer mail can still be added later (see add_mail).
    async def create_empty(self, created_by: str = "") -> Extraction:
        return await self.extraction_database.create_empty_extraction(created_by)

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
        return await self.extraction_controller.continue_extraction(
            extraction, await asyncio.to_thread(self._compose_message, mails, extraction.sales_answers), self._pictures(mails)
        )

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
            attachments = await asyncio.to_thread(_with_measured_logos, self.requests_folder / mail.id, attachments)
            mails.append(mail.model_copy(update={"attachments": attachments}))
        if not found:
            raise NotFoundError("Attachment", attachment_id)
        return await self.extraction_database.save_extraction(extraction.model_copy(update={"mails": mails}))

    async def reextract(self, extraction_id: str) -> Extraction:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        if not extraction.mails:
            raise ConflictError(f"Extraction {extraction_id} was not made from a mail")
        return await self.extraction_controller.continue_extraction(
            extraction,
            await asyncio.to_thread(self._compose_message, extraction.mails, extraction.sales_answers),
            self._pictures(extraction.mails),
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
            message = await asyncio.to_thread(self._compose_message, extraction.mails, sales_answers)
        else:
            message = extraction.message.split(SALES_ANSWERS_HEADING)[0].rstrip() + "\n\n" + _sales_answers_text(sales_answers)
        return await self.extraction_controller.continue_extraction(extraction, message, self._pictures(extraction.mails))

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
        # Written again first when the articles of the quote changed; the run is read afterwards, as it is stored then.
        follow_up = await self.extraction_controller.current_follow_up(extraction_id)
        if not follow_up.email.strip():
            raise ConflictError(NO_REPLY)
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        text = remove_placeholder_lines(follow_up.email)
        if self.translation_controller is not None:
            text = await self.translation_controller.mail_for_output(extraction, text)
        subject, body = split_subject(text)
        # The reply answers the customer's latest mail and quotes it. A mail a colleague forwarded is never quoted: its internal notes
        # would go to the customer.
        answered = next((mail for mail in reversed(extraction.mails) if mail.sender_email and not self._is_own(mail.sender_email)), None)
        last_mail = answered or (extraction.mails[-1] if extraction.mails else None)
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
        # Logos that cannot be printed as they are: the mail tells which data an order needs (Tim, 29.12.2026). Added here and not by the
        # model, so the words stay the company's own.
        logos = await asyncio.to_thread(self._logos_unfit_for_print, extraction.mails)
        if logos:
            mail_words = language if quote is not None else mail_language(extraction)
            body = with_print_data_note(body, len(logos), mail_words, before_closing=follow_up.type == FollowUpType.QUOTE)
        # The salesperson's name stands right below the closing greeting (Tim, 21.12.2026), above the signature.
        sales_rep = draft.header.sales_rep.strip() if draft is not None else ""
        member = self.staff_directory.member(sales_rep) if self.staff_directory is not None and sales_rep else None
        body = f"{body.rstrip()}\n{member.name if member is not None else sales_rep}".rstrip()
        eml = build_reply_eml(
            to_name=to_name,
            to_email=to_email,
            subject=reply_subject(
                last_mail.subject if last_mail else "",
                fallback=subject or FALLBACK_SUBJECTS[language],
                prefix=REPLY_PREFIXES[language],
            ),
            body=body,
            attachments=attachments,
            signature=self._signature(member) if member is not None else None,
            original=self._original(answered) if answered is not None else None,
            language=language,
        )
        kind = "Offerte" if follow_up.type == FollowUpType.QUOTE else "Rueckfrage"
        number = f"_{quote.number}" if quote is not None and quote.number else ""
        return f"{kind}{number}_{date.today():%Y-%m-%d}.eml", eml

    # The names of the logos an order needs in another form, each once. Mails from before 29.12.2026 are measured now.
    def _logos_unfit_for_print(self, mails: list[ReceivedMail]) -> set[str]:
        attachments = [item for mail in mails for item in _with_measured_logos(self.requests_folder / mail.id, mail.attachments)]
        return {attachment.file_name for attachment in logos_unfit_for_print(attachments)}

    # The customer's mail as it came in, with its formatting and pictures; None when its file is gone.
    def _original(self, mail: ReceivedMail) -> IncomingMail | None:
        for file in sorted((self.requests_folder / mail.id).glob("original.*")):
            try:
                return read_mail(file.name, file.read_bytes())
            except (MailReadError, OSError) as e:
                logger.warning(f"The mail {file} could not be read for the reply: {e}")
        return None

    def _signature(self, member: StaffMember) -> Signature:
        details = person_details(member.name, member.function, member.phone, member.email)
        # The person's own signature, else the company's with their details.
        for code in (member.code, SIGNATURE_TEMPLATE) if self.signatures_folder is not None else ():
            for file in [self.signatures_folder / f"{code}{extension}" for extension in (".eml", ".msg")] if code else []:
                if not file.is_file():
                    continue
                try:
                    mail = read_mail(file.name, file.read_bytes())
                except (MailReadError, OSError) as e:
                    logger.warning(f"The signature {file.name} could not be read: {e}")
                    continue
                return signature_from_template(mail, details) if code == SIGNATURE_TEMPLATE else signature_from_mail(mail)
        return signature_from_lines([member.function, member.phone, member.email])

    # The project for layout proposals as a JSON file (Tim, 15.12.2026), which an AI assistant connected to the CRM creates there; see
    # utils/layout_project.py. It has no prices: the graphics team does not need them.
    async def build_layout_project(self, extraction_id: str) -> tuple[str, bytes]:
        if self.layout_template is None or not self.layout_template.is_file():
            raise ConflictError("Die Vorlage für das Layoutprojekt fehlt (data/vorlagen/layoutprojekt.json).")
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        try:
            project, missing = fill_layout_template(read_layout_template(self.layout_template), self._layout_values(extraction))
        except LayoutTemplateError as e:
            raise ConflictError(f"Die Vorlage {self.layout_template.name} ist fehlerhaft: {e}") from e
        if missing:
            raise ConflictError(f"Für das Layoutprojekt fehlt noch: {', '.join(missing)}. Bitte Firma und Artikel in der Offerte prüfen.")
        number = extraction.draft.number if extraction.draft is not None else ""
        data = json.dumps(project, ensure_ascii=False, indent=2).encode("utf-8")
        return safe_file_name(f"Layoutvorschlag{f'_{number}' if number else ''}_{date.today():%Y-%m-%d}.json"), data

    # Everything the template can name. The texts are German, the language the salespeople and the graphics team work in.
    def _layout_values(self, extraction: Extraction) -> dict[str, object]:
        draft = extraction.draft or QuoteDraft()
        customer = draft.customer
        fields = {field.key: str(field.value).strip() for field in extraction.fields if field.value not in (None, "")}
        mails = [mail for mail in extraction.mails if not self._is_own(mail.sender_email)]
        articles = self._layout_articles(extraction, fields)
        logos = [
            (attachment.file_name, self._attachment_path(mail, attachment))
            for mail in extraction.mails
            for attachment in mail.attachments
            if attachment.category == AttachmentCategory.LOGO
        ]
        logo_names = list(dict.fromkeys(name for name, _ in logos))
        counted = [colours for name, path in logos if path.is_file() and (colours := count_logo_colours(name, path.read_bytes()))]
        colour_names = list(dict.fromkeys(colour for _, names in counted for colour in names))
        spot = spot_colours([*(f"{mail.subject}\n{mail.body}" for mail in mails), *(position.details for position in draft.positions)])
        logo_colours = ", ".join(spot)
        if not logo_colours and logo_names:
            # A picture file does not say which Pantone colour is meant, so only what was seen is named.
            logo_colours = f"Anhang ({', '.join(colour_names)}, PMS nicht angegeben)" if colour_names else "Anhang"
        staff = self.staff_directory
        designers = [member.name for member in staff.graphic_designers()] if staff is not None else []
        # A house account of the customer list is no person (see StaffDirectory.lacks_sales_rep).
        sales_rep = draft.header.sales_rep.strip()
        if self.staff_directory is not None and self.staff_directory.lacks_sales_rep(sales_rep):
            sales_rep = ""
        designer = staff.designer_for(sales_rep) if staff is not None else None
        company = customer.company.strip() or draft.customer_name.strip()
        names = [article.article for article in articles]
        wish_date = _swiss_date(fields.get(WISH_DATE_FIELD, ""))
        request_text = "\n\n".join(mail.body.strip() for mail in mails)
        if len(request_text) > MAX_LAYOUT_REQUEST_CHARS:
            request_text = request_text[:MAX_LAYOUT_REQUEST_CHARS].rstrip() + " [… gekürzt]"
        notes = [
            " · ".join(
                part
                for part in (
                    f"Offerte {draft.number}" if draft.number else "",
                    f"Kundennummer {customer.number}" if customer.number else "",
                    f"VK {sales_rep}" if sales_rep else "",
                )
                if part
            ),
            *(_layout_note(index, article) for index, article in enumerate(articles, 1)),
            f"Wunschtermin des Kunden für die Lieferung: {wish_date} (nicht die Deadline der Grafik)" if wish_date else "",
            f"Logos: {', '.join(logo_names)}" if logo_names else "Logos: keine in der Anfrage",
            f"\nAnfrage des Kunden:\n{request_text}" if request_text else "",
        ]
        return {
            "project_name": project_name(names, MAX_PROJECT_NAME),
            "customer": company,
            "customer_number": customer.number.strip(),
            "contact": re.sub(r"^(Herr|Frau)\s+", "", customer.contact.strip()),
            "contact_email": customer.email.strip(),
            "quote_number": draft.number,
            "sales_rep": sales_rep,
            "designer": designer.name if designer is not None else "",
            "designers": " oder ".join(designers),
            "today": date.today().isoformat(),
            "articles": per_article(names),
            "article_numbers": per_article([article.number for article in articles]),
            "colours": per_article([article.colours for article in articles]),
            "finishings": per_article([article.finishing for article in articles]),
            "proposal_count": f"{len(articles)} (pro Artikel 1x)" if len(articles) > 1 else "1",
            "logo_colours": logo_colours,
            "logos": logo_names,
            "customer_date": wish_date,
            "notes": "\n".join(note for note in notes if note),
            "article_list": [_layout_entry(article) for article in articles],
        }

    # The articles to lay out: the quote's, the same one in several quantities once; without a quote, what the request says.
    def _layout_articles(self, extraction: Extraction, fields: dict[str, str]) -> list[LayoutArticle]:
        links = [link.rstrip(".,;)>") for mail in extraction.mails for link in SAMPLE_LINK.findall(mail.body)]
        found: dict[tuple[str, ...], LayoutArticle] = {}
        for position in extraction.draft.positions if extraction.draft is not None else []:
            if position.type != QuoteLineType.PRODUCT or position.closing or position.ancillary_for:
                continue
            lines = [line.strip() for line in position.description.splitlines() if line.strip()]
            colours = position.color.strip() or next(
                (line.split(":", 1)[1].strip() for line in lines if line.startswith(COLOUR_LINE_PREFIXES)), ""
            )
            supplier_article = position.supplier_article
            article = LayoutArticle(
                article=lines[0] if lines else "",
                number=(position.product_reference or "").strip(),
                supplier_number=supplier_article.article_number if supplier_article is not None else "",
                colours=colours,
                finishing=" + ".join(line.split(":", 1)[1].strip() for line in finishing_lines(self._finishing_details(position))),
                quantities=[],
                link=self._sample_link(position, links),
            )
            entry = found.setdefault((article.article, article.number, article.colours, article.finishing), article)
            entry.quantities.append(f"{position.quantity:g} {position.unit or 'Stk'}")
        if found:
            return list(found.values())
        if not fields.get(ARTICLE_FIELD):
            return []
        return [
            LayoutArticle(
                article=fields[ARTICLE_FIELD],
                number=fields.get("artikelnummer", ""),
                colours=fields.get("artikelfarbe", ""),
                finishing=fields.get("veredelung_verfahren", ""),
                quantities=[fields["menge"]] if fields.get("menge") else [],
            )
        ]

    # The details with the finishing line: a finishing chosen before the text followed it has none, then the shop names it.
    def _finishing_details(self, position: DraftPosition) -> str:
        if finishing_lines(position.details) or not position.finishing or self.onlineshop_controller is None:
            return position.details
        return self.onlineshop_controller.finishing_details(
            position.product_reference or "", position.finishing, position.finishing_sides, position.details
        )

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
    # The way of sending is marked with «x» in its column.
    async def build_sample_order_eml(self, extraction_id: str, order: SampleOrderInput, signed_by: str = "") -> tuple[str, bytes]:
        template, rows, subject, number, sender = await self._sample_order(extraction_id, order, signed_by)
        try:
            eml = fill_sample_order(template, rows, subject, sender)
        except SampleOrderTemplateError as e:
            raise ConflictError(str(e)) from e
        return f"Musterbestellung{f'_{number}' if number else ''}_{date.today():%Y-%m-%d}.eml", eml

    # The store's template, the samples, the subject, the quote number and who signs the order: the person who orders it (signed_by, the
    # user of the tool, Tim 22.12.2026), else the quote's salesperson.
    async def _sample_order(
        self, extraction_id: str, order: SampleOrderInput, signed_by: str = ""
    ) -> tuple[bytes, list[SampleRow], str, str, dict[str, str]]:
        if self.sample_order_template is None or not self.sample_order_template.is_file():
            raise NotFoundError("Sample order template", "musterbestellung.eml")
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        draft = extraction.draft
        samples = self._sample_rows(extraction) if order.rows is None else order.rows
        rows = [_shipped(row, order.shipping) for row in samples] if order.filled else []
        company = ((draft.customer.company or draft.customer_name) if draft is not None else "").strip()
        number = draft.number if draft is not None else ""
        subject = "Musterbestellung " + " · ".join(part for part in (company, f"Offerte {number}" if number else "") if part)
        signer = signed_by.strip() or (draft.header.sales_rep.strip() if draft is not None else "")
        member = self.staff_directory.member(signer) if self.staff_directory is not None and signer else None
        sender = person_details(
            member.name if member is not None else signer,
            member.function if member is not None else "",
            member.phone if member is not None else "",
            member.email if member is not None else "",
        )
        return self.sample_order_template.read_bytes(), rows, subject.strip(), number, sender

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
        rows = [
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
        rows = rows or self._named_sample_rows(extraction, quantity, links, staff, reference)
        # An article quoted in several quantities is one sample.
        return [row for index, row in enumerate(rows) if row not in rows[:index]]

    # Without a position (a customer who wants nothing but a sample gets no quote): the shop articles the request names by their number.
    def _named_sample_rows(self, extraction: Extraction, quantity: str, links: list[str], staff: str, reference: str) -> list[SampleRow]:
        shop = self.onlineshop_controller
        if shop is None or (extraction.draft is not None and extraction.draft.positions):
            return []
        colours = next((str(field.value) for field in extraction.fields if field.key in COLOUR_FIELD_KEYS and field.value), "")
        rows = []
        for number, _ in shop.articles_by_supplier_number(extraction.message):
            article = shop.find_article(number)
            position = DraftPosition(
                id=number, source=PositionSource.SHOP, type=QuoteLineType.PRODUCT, product_reference=number, description="", quantity=1
            )
            rows.append(
                SampleRow(
                    supplier=self._sample_supplier(position),
                    quantity=quantity,
                    link=self._sample_link(position, links),
                    colour=(shop.named_colour(number, colours) if article is not None else "") or colours or SAMPLE_ANY_COLOUR,
                    staff=staff,
                    reference=reference,
                )
            )
        return rows

    def _sample_supplier(self, position: DraftPosition) -> str:
        if position.supplier_article is not None and position.supplier_article.supplier_number:
            return position.supplier_article.supplier_number
        reference = (position.product_reference or "").strip()
        article = self.onlineshop_controller.find_article(reference) if self.onlineshop_controller is not None and reference else None
        if article is not None and article.erp_supplier_number:
            return article.erp_supplier_number
        return reference.split("_")[0] if "_" in reference else ""

    # The customer's own link to the article in the shop (shop links carry the number as «140-00343» or «variant=140_00344»), else the article's
    # shop page, else the maker's page of a supplier article.
    def _sample_link(self, position: DraftPosition, links: list[str]) -> str:
        reference = (position.product_reference or "").strip()
        if reference:
            forms = {reference, reference.replace("_", "-")}
            # Only links to the shop itself: the sample order goes to colleagues, who trust its links.
            found = next((link for link in links if self._is_shop_link(link) and any(form in link for form in forms)), "")
            if found:
                return found
            shop_link = self.onlineshop_controller.product_link(reference, position.color) if self.onlineshop_controller is not None else ""
            if shop_link:
                return shop_link
        return position.supplier_article.url if position.supplier_article is not None else ""

    def _is_shop_link(self, link: str) -> bool:
        if self.onlineshop_controller is None:
            return False
        try:
            host = urlparse(link).hostname or ""
            shop = urlparse(self.onlineshop_controller.get_config().shop_url).hostname or ""
        except ValueError:
            return False
        return bool(shop) and host.removeprefix("www.") == shop.removeprefix("www.")

    def _staff_code(self, name: str) -> str:
        if not name.strip() or self.staff_directory is None:
            return ""
        wanted = name.strip().casefold()
        return next(
            (member.code for member in self.staff_directory.members() if wanted in (member.name.casefold(), member.code.casefold())), ""
        )

    async def _receive(self, file_name: str, data: bytes) -> ReceivedMail:
        try:
            incoming = await asyncio.to_thread(read_mail, file_name, data)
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
            text = await asyncio.to_thread(
                read_attachment_text, incoming_attachment.file_name, incoming_attachment.data, self.document_readers
            )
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
        attachments = await asyncio.to_thread(_with_measured_logos, folder, attachments)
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
            elif is_no_reply_address(mail.sender_email):
                sender = f"{mail.sender_name or 'Formular'} (automatischer Absender ohne Postfach), der Kunde steht im Text"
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

    # The pictures that may show the article, for a request that names none: the product pictures, else those in the mail text, which the
    # rules take for a signature.
    def _pictures(self, mails: list[ReceivedMail]) -> list[RequestPicture]:
        found = [(mail, attachment) for mail in mails for attachment in mail.attachments if is_image(attachment.file_name)]
        products = [(mail, attachment) for mail, attachment in found if attachment.category in TEXT_CATEGORIES]
        inline = [
            (mail, attachment)
            for mail, attachment in found
            if attachment.category == AttachmentCategory.IRRELEVANT
            and attachment.category_source == CategorySource.RULE
            and attachment.size >= SMALL_IMAGE_BYTES
        ]
        return [RequestPicture(attachment.file_name, self._attachment_path(mail, attachment)) for mail, attachment in products or inline]

    def _is_own(self, email: str) -> bool:
        return is_own_address(email, self.own_mail_domains)

    # Whether a further mail comes from the customer of the run: own mails (forwarded or typed in) and mails without a sender always
    # fit, a customer mail fits when the run has no customer mail yet or one from the same mail domain (a colleague of the customer).
    def _same_customer(self, mails: list[ReceivedMail], mail: ReceivedMail) -> bool:
        domain = _mail_domain(mail.sender_email)
        if not domain or self._is_own(mail.sender_email):
            return True
        domains = {
            _mail_domain(other.sender_email)
            for other in mails
            if not self._is_own(other.sender_email) and not is_no_reply_address(other.sender_email)
        } - {""}
        return not domains or domain in domains

    def _attachment_path(self, mail: ReceivedMail, attachment: ReceivedAttachment) -> Path:
        return self.requests_folder / mail.id / attachment.stored_name

    @staticmethod
    def _mails_of(extraction: Extraction) -> list[ReceivedMail]:
        return list(extraction.mails)


SALES_ANSWERS_HEADING = "=== Angaben des Verkaufs"


# The attachments with the size and fonts of each logo that was not measured yet.
def _with_measured_logos(folder: Path, attachments: list[ReceivedAttachment]) -> list[ReceivedAttachment]:
    measured = []
    for attachment in attachments:
        path = folder / attachment.stored_name
        if (
            attachment.category == AttachmentCategory.LOGO
            and attachment.pixels is None
            and attachment.live_fonts is None
            and path.is_file()
        ):
            attachment = measured_logo(attachment, path.read_bytes())
        measured.append(attachment)
    return measured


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
    # Each field is one line of the order, also when it was typed or pasted with line breaks.
    values = {key: " ".join(value.split()) for key, value in row.model_dump(exclude={"collector", "immediate", "express"}).items()}
    return SampleRow(**{**values, column: SAMPLE_MARK})


def _layout_entry(article: LayoutArticle) -> dict[str, object]:
    entry = {
        "Artikel": article.article,
        "Artikelnummer": article.number,
        "Artikelnummer Lieferant": article.supplier_number,
        "Farben": article.colours,
        "Veredelung": article.finishing,
        "Mengen": article.quantities,
        "Link": article.link,
    }
    return {key: value for key, value in entry.items() if value}


def _layout_note(index: int, article: LayoutArticle) -> str:
    parts = [
        article.article,
        f"Art. {article.number}" if article.number else "",
        article.colours,
        " / ".join(article.quantities),
        article.finishing,
        article.link,
    ]
    return f"{index}) " + ", ".join(part for part in parts if part)


# «2027-02-01» as «01.02.2027»; any other text stays.
def _swiss_date(text: str) -> str:
    try:
        return f"{date.fromisoformat(text):%d.%m.%Y}"
    except ValueError:
        return text
