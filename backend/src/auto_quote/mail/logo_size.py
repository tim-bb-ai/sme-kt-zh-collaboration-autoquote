import json
import re
from collections.abc import Iterable
from pathlib import Path

from loguru import logger

from auto_quote.documents.reader.isolated import DocumentReadError, read_isolated
from auto_quote.documents.reader.worker import PDF_LOGO, PICTURE_SIZE
from auto_quote.mail.logo_colours import IMAGE_EXTENSIONS
from auto_quote.models.quote import QuoteLanguage
from auto_quote.models.received_mail import AttachmentCategory, CategorySource, ReceivedAttachment


# Whether the customer's logo meets what bb needs for printing (Tim, 29.12.2026). For the quote any file will do; the reply mail only tells
# which data an order needs.
PDF_EXTENSIONS = {".pdf", ".ai"}
PDF_START = b"%PDF"
# The longer side a logo picture needs: 8.5 cm at 300 dpi. The shop has no print sizes per article, so it is one limit for all.
MIN_LOGO_SIDE = 1000
LOGO_FINE_FOR_QUOTE = {
    QuoteLanguage.GERMAN: ("Für die Offerte genügt Ihr Logo.", "Für die Offerte genügen Ihre Logos."),
    QuoteLanguage.ENGLISH: ("Your logo is fine for the quote.", "Your logos are fine for the quote."),
    QuoteLanguage.FRENCH: ("Pour l’offre, votre logo suffit.", "Pour l’offre, vos logos suffisent."),
    QuoteLanguage.ITALIAN: ("Per l’offerta il Suo logo è sufficiente.", "Per l’offerta i Suoi loghi sono sufficienti."),
}
# The German sentence after the colon is Tim's wording and stays as it is.
VECTOR_DATA_FOR_ORDER = {
    QuoteLanguage.GERMAN: (
        "Falls es zum Auftrag kommt: Die Daten benötigen wir vektorisiert, entweder als eps, ai oder pdf mit mind. 300 dpi und "
        "vektorisierten Schriften."
    ),
    QuoteLanguage.ENGLISH: (
        "If you place an order, we need the data in vector format, either as eps, ai or pdf with at least 300 dpi and fonts converted to "
        "outlines."
    ),
    QuoteLanguage.FRENCH: (
        "En cas de commande, nous avons besoin des données vectorisées, soit en eps, ai ou pdf, avec au moins 300 dpi et des polices "
        "vectorisées."
    ),
    QuoteLanguage.ITALIAN: (
        "In caso di ordine abbiamo bisogno dei dati vettoriali, in formato eps, ai o pdf, con almeno 300 dpi e font convertiti in "
        "tracciati."
    ),
}
# A paragraph that is part of a list («1. Für welche Firma …»).
LIST_PARAGRAPH = re.compile(r"\s*(?:\d+[.)]|[-•*])\s")


# The attachment with what its file tells: width and height in pixels (None for vector files) and whether it still has fonts.
def measured_logo(attachment: ReceivedAttachment, data: bytes) -> ReceivedAttachment:
    extension = Path(attachment.file_name).suffix.lower()
    is_pdf = extension in PDF_EXTENSIONS and PDF_START in data[:1024]
    pixels, live_fonts = None, False
    if is_pdf or extension in IMAGE_EXTENSIONS:
        # The file is opened by a program of its own, like every other file from outside.
        try:
            answer = json.loads(read_isolated(PDF_LOGO if is_pdf else PICTURE_SIZE, data))
        except (DocumentReadError, OSError, ValueError) as e:
            logger.warning(f"Logo {attachment.file_name} could not be measured: {e}")
            return attachment
        pixels, live_fonts = answer if is_pdf else (answer, False)
    return attachment.model_copy(update={"pixels": tuple(pixels) if pixels else None, "live_fonts": live_fonts})


# The logos that do not meet what printing needs: all of them, when none is a vector file with outlined fonts or a large picture. Pictures
# in the mail text are left out, they belong to the signature, unless the salesperson says they are the logo.
def logos_unfit_for_print(attachments: Iterable[ReceivedAttachment]) -> list[ReceivedAttachment]:
    logos = [
        attachment
        for attachment in attachments
        if attachment.category == AttachmentCategory.LOGO
        and (not attachment.inline or attachment.category_source == CategorySource.SALESPERSON)
    ]
    enough = any(not logo.live_fonts and (logo.pixels is None or max(logo.pixels) >= MIN_LOGO_SIDE) for logo in logos)
    return [] if enough else logos


# The reply mail with the paragraph on the data an order needs: before the closing sentence, or before the greeting when a list ends the
# mail or the mail asks for missing details.
def with_print_data_note(body: str, logos: int, language: QuoteLanguage, before_closing: bool) -> str:
    paragraph = f"{LOGO_FINE_FOR_QUOTE[language][min(logos, 2) - 1]} {VECTOR_DATA_FOR_ORDER[language]}"
    paragraphs = re.split(r"\n[ \t]*\n", body.strip())
    place = len(paragraphs) - 1
    if before_closing and place > 2 and not LIST_PARAGRAPH.match(paragraphs[place - 1]):
        place -= 1
    return "\n\n".join([*paragraphs[:place], paragraph, *paragraphs[place:]])
