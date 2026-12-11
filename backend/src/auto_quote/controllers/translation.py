from loguru import logger

from auto_quote.controllers.staff_directory import StaffDirectory
from auto_quote.errors import ConflictError, LLMResponseError
from auto_quote.llm.llm import LLM, LLMMessage, LLMRole
from auto_quote.models.extraction import Extraction, ExtractionDatabase, ReplyLanguage, get_current_draft, get_latest_quote
from auto_quote.models.quote import Quote, QuoteLanguage
from auto_quote.models.quote_draft import QuoteTranslation, TranslatedText
from auto_quote.utils.json_schema import build_strict_object
from auto_quote.utils.offer_text import printed_quote


LANGUAGE_NAMES = {
    QuoteLanguage.GERMAN: "German (Switzerland, ss instead of ß)",
    QuoteLanguage.ENGLISH: "English (British spelling)",
    QuoteLanguage.FRENCH: "French (Switzerland)",
    QuoteLanguage.ITALIAN: "Italian (Switzerland)",
}
REPLY_LANGUAGES = {
    ReplyLanguage.GERMAN: QuoteLanguage.GERMAN,
    ReplyLanguage.ENGLISH: QuoteLanguage.ENGLISH,
    ReplyLanguage.FRENCH: QuoteLanguage.FRENCH,
    ReplyLanguage.ITALIAN: QuoteLanguage.ITALIAN,
}
TRANSLATION_SYSTEM_PROMPT = (
    "You translate the texts of a quote of bb trading werbeartikel ag, a Swiss supplier of promotional products, for its customer. "
    "Translate each text into {language}; a text already in that language stays as it is.\n"
    "- Keep product names, brands, article numbers, sizes, units, colour codes (e.g. Pantone), numbers and amounts exactly as they are.\n"
    "- Keep the line breaks and the structure of each text, e.g. a label followed by a colon at the start of a line.\n"
    "- Promotional products wording (English / French / Italian): Veredelung = branding / marquage / personalizzazione, "
    "Druck = print / impression / stampa, Gravur = engraving / gravure / incisione, Stick = embroidery / broderie / ricamo, "
    "Position = print position / emplacement d'impression / posizione di stampa, "
    "Drucknebenkosten = print setup costs / frais techniques / costi tecnici di stampa, "
    "Porto und Verpackung = postage and packing / frais de port et d'emballage / spese di porto e imballaggio, "
    "Offerte = quote / offre / offerta.\n"
    "- A salutation becomes the usual salutation of a business letter (e.g. 'Guten Tag Herr Muster' becomes 'Dear Mr Muster', "
    "'Bonjour Monsieur Muster' or 'Buongiorno signor Muster'); in a contact name only the title is translated (e.g. 'Frau Anna "
    "Muster' becomes 'Ms Anna Muster', 'Madame Anna Muster' or 'Signora Anna Muster').\n"
    "- Plain text only, no Markdown. Do not add or leave out content.\n"
    "Return the translations in the order of the texts, exactly one for each text."
)


class TranslationController:
    """Writes the customer documents (quote PDF, reply mail) in the language of the quote. The texts of the draft stay German, the
    language the salespeople work in; the model translates them when the quote goes out in another language. The translations are kept
    in the draft, so a text is translated once and again only when the salesperson changes it."""

    def __init__(self, llm: LLM, extraction_database: ExtractionDatabase, staff_directory: StaffDirectory | None = None):
        self.llm = llm
        self.extraction_database = extraction_database
        # The function of the salesperson (VK) below the signature is translated too (Tim, 02.12.2026: the whole quote).
        self.staff_directory = staff_directory

    # The quote as it is printed: the latest quote with its title, salutation and positions in the language of the quote.
    async def quote_for_output(self, extraction: Extraction) -> Quote | None:
        quote = printed_quote(get_latest_quote(extraction))
        if quote is None or quote.language == QuoteLanguage.GERMAN:
            return quote
        function = self._sales_function(quote)
        translations = await self._translate(extraction, [*_quote_texts(quote), function], quote.language)
        return quote.model_copy(
            update={
                "sales_function": translations.get(function, function),
                "title": translations.get(quote.title, quote.title),
                "salutation": translations.get(quote.salutation, quote.salutation),
                "contact": translations.get(quote.contact, quote.contact),
                # In the address only the contact person changes (Herr/Frau); company, street and place stay as they are.
                "address": [translations.get(line, line) if _is_contact_line(line, quote) else line for line in quote.address],
                "payment_terms": translations.get(quote.payment_terms, quote.payment_terms),
                "delivery_texts": [translations.get(text, text) for text in quote.delivery_texts],
                "lines": [
                    line.model_copy(
                        update={
                            "description": translations.get(line.description, line.description),
                            "details": translations.get(line.details, line.details),
                        }
                    )
                    for line in quote.lines
                ],
            }
        )

    # The reply mail in the language of the quote. The model wrote it in the language of the request (or the one chosen for replies).
    async def mail_for_output(self, extraction: Extraction, text: str) -> str:
        quote = get_latest_quote(extraction)
        if quote is None or not text.strip() or mail_language(extraction) == quote.language:
            return text
        translations = await self._translate(extraction, [text], quote.language)
        return translations.get(text, text)

    # The texts of the quote in its language, translated where still missing, for the salesperson to check.
    async def quote_translation(self, extraction_id: str) -> QuoteTranslation:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        quote = printed_quote(get_latest_quote(extraction))
        if quote is None or quote.language == QuoteLanguage.GERMAN:
            return QuoteTranslation(language=QuoteLanguage.GERMAN, texts=[])
        texts = list(dict.fromkeys(text for text in [*_quote_texts(quote), self._sales_function(quote)] if text.strip()))
        translations = await self._translate(extraction, texts, quote.language)
        return QuoteTranslation(
            language=quote.language, texts=[TranslatedText(source=text, text=translations.get(text, text)) for text in texts]
        )

    # A translation corrected by the salesperson; the PDF uses it from now on.
    async def set_translation(self, extraction_id: str, translated: TranslatedText) -> QuoteTranslation:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        draft = get_current_draft(extraction)
        quote = get_latest_quote(extraction)
        if draft is None or quote is None or quote.language == QuoteLanguage.GERMAN:
            raise ConflictError("The quote has no translation to correct")
        language_texts = {**draft.translations.get(quote.language, {}), translated.source: translated.text.strip()}
        stored = {**draft.translations, quote.language: language_texts}
        await self.extraction_database.save_draft(extraction_id, draft.model_copy(update={"translations": stored}))
        return await self.quote_translation(extraction_id)

    async def translate_draft(self, extraction_id: str) -> None:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        await self.quote_for_output(extraction)

    # The function of the quote's salesperson from the staff list (German), e.g. "Kundenberater"; empty without one.
    def _sales_function(self, quote: Quote) -> str:
        if self.staff_directory is None or not quote.sales_contact:
            return ""
        member = self.staff_directory.member(quote.sales_contact[0])
        return member.function if member is not None else ""

    async def _translate(self, extraction: Extraction, texts: list[str], language: QuoteLanguage) -> dict[str, str]:
        draft = get_current_draft(extraction)
        known = dict(draft.translations.get(language, {})) if draft is not None else {}
        missing = list(dict.fromkeys(text for text in texts if text.strip() and text not in known))
        if not missing:
            return known
        translated = await self._ask_model(missing, language)
        known.update(translated)
        if draft is not None:
            # Read again, so an edit made while the model was translating is kept; only the translations are written.
            fresh = get_current_draft(await self.extraction_database.get_extraction_by_id(extraction.id))
            if fresh is not None:
                stored = {**fresh.translations, language: {**fresh.translations.get(language, {}), **translated}}
                await self.extraction_database.save_draft(extraction.id, fresh.model_copy(update={"translations": stored}))
        return known

    async def _ask_model(self, texts: list[str], language: QuoteLanguage) -> dict[str, str]:
        schema = build_strict_object(properties={"translations": {"type": "array", "items": {"type": "string"}}})
        numbered = "\n\n".join(f'<text id="{index + 1}">\n{text}\n</text>' for index, text in enumerate(texts))
        result = await self.llm.generate_json(
            messages=[
                LLMMessage(role=LLMRole.SYSTEM, content=TRANSLATION_SYSTEM_PROMPT.format(language=LANGUAGE_NAMES[language])),
                LLMMessage(role=LLMRole.USER, content=f"{len(texts)} texts:\n\n{numbered}"),
            ],
            json_schema=schema,
            schema_name="translation",
        )
        translations = result.get("translations")
        if not isinstance(translations, list) or len(translations) != len(texts):
            logger.error(f"The model returned {len(translations or [])} translations for {len(texts)} texts")
            raise LLMResponseError("The model did not return one translation for each text")
        return {text: str(translation).strip() for text, translation in zip(texts, translations, strict=True)}


# The language the reply mail was written in: the one chosen for replies, else the language of the request (the model's quote).
def mail_language(extraction: Extraction) -> QuoteLanguage:
    if extraction.reply_language in REPLY_LANGUAGES:
        return REPLY_LANGUAGES[extraction.reply_language]
    model_quote = extraction.adjustments[-1].quote if extraction.adjustments else extraction.quote
    return model_quote.language if model_quote is not None else QuoteLanguage.GERMAN


# The contact's line of the address, also with Frau or Herr in front (QuoteDraft.to_quote).
def _is_contact_line(line: str, quote: Quote) -> bool:
    return bool(quote.contact.strip()) and line.strip().endswith(quote.contact.strip())


def _quote_texts(quote: Quote) -> list[str]:
    texts = [quote.title, quote.salutation, quote.contact, *(line for line in quote.address if _is_contact_line(line, quote))]
    texts += [quote.payment_terms, *quote.delivery_texts]
    for line in quote.lines:
        texts += [line.description, line.details]
    return [text for text in texts if text and text.strip()]
