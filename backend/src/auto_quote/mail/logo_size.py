import json
import re
from collections.abc import Iterable
from pathlib import Path

from loguru import logger

from auto_quote.documents.reader.isolated import DocumentReadError, read_isolated
from auto_quote.documents.reader.worker import PDF_PICTURE_SIZE, PICTURE_SIZE
from auto_quote.mail.logo_colours import IMAGE_EXTENSIONS
from auto_quote.models.quote import QuoteLanguage
from auto_quote.models.received_mail import AttachmentCategory, CategorySource, ReceivedAttachment


# Whether a logo is large enough to print (Tim, 29.12.2026): when it is not, the reply mail asks for vector data in bb's own words.
PDF_EXTENSION = ".pdf"
# The longer side a logo picture needs: 8.5 cm at 300 dpi. The shop has no print sizes per article, so it is one limit for all.
MIN_LOGO_SIDE = 1000
LOGO_TOO_SMALL = {
    QuoteLanguage.GERMAN: ("Ihr Logo ist für den Druck zu klein.", "Ihre Logos sind für den Druck zu klein."),
    QuoteLanguage.ENGLISH: ("Your logo is too small for printing.", "Your logos are too small for printing."),
    QuoteLanguage.FRENCH: ("Votre logo est trop petit pour l’impression.", "Vos logos sont trop petits pour l’impression."),
    QuoteLanguage.ITALIAN: ("Il Suo logo è troppo piccolo per la stampa.", "I Suoi loghi sono troppo piccoli per la stampa."),
}
# The German sentence is Tim's wording and stays as it is.
VECTOR_DATA_NEEDED = {
    QuoteLanguage.GERMAN: (
        "Die Daten benötigen wir vektorisiert, entweder als eps, ai oder pdf mit mind. 300 dpi und vektorisierten Schriften."
    ),
    QuoteLanguage.ENGLISH: "We need the data in vector format, either as eps, ai or pdf with at least 300 dpi and fonts converted to outlines.",
    QuoteLanguage.FRENCH: (
        "Nous avons besoin des données vectorisées, soit en eps, ai ou pdf, avec au moins 300 dpi et des polices vectorisées."
    ),
    QuoteLanguage.ITALIAN: "Abbiamo bisogno dei dati vettoriali, in formato eps, ai o pdf, con almeno 300 dpi e font convertiti in tracciati.",
}
# A paragraph that is part of a list («1. Für welche Firma …»).
LIST_PARAGRAPH = re.compile(r"\s*(?:\d+[.)]|[-•*])\s")


# Width and height of a logo in pixels; None for vector files and for files that do not tell.
def logo_pixels(file_name: str, data: bytes) -> tuple[int, int] | None:
    extension = Path(file_name).suffix.lower()
    if extension not in IMAGE_EXTENSIONS | {PDF_EXTENSION}:
        return None
    # The file is opened by a program of its own, like every other file from outside.
    try:
        size = json.loads(read_isolated(PDF_PICTURE_SIZE if extension == PDF_EXTENSION else PICTURE_SIZE, data))
    except (DocumentReadError, OSError, ValueError) as e:
        logger.warning(f"The size of logo {file_name} could not be read: {e}")
        return None
    return (size[0], size[1]) if size else None


# The logos the customer has to send again: all of them, when none is a vector file or large enough. Pictures in the mail text are left
# out, they belong to the signature, unless the salesperson says they are the logo.
def too_small_logos(attachments: Iterable[ReceivedAttachment]) -> list[ReceivedAttachment]:
    logos = [
        attachment
        for attachment in attachments
        if attachment.category == AttachmentCategory.LOGO
        and (not attachment.inline or attachment.category_source == CategorySource.SALESPERSON)
    ]
    enough = any(logo.pixels is None or max(logo.pixels) >= MIN_LOGO_SIDE for logo in logos)
    return [] if enough else logos


# The reply mail with the paragraph that asks for vector data: before the closing sentence, or before the greeting when a list ends the
# mail or the mail asks for missing details.
def with_vector_request(body: str, logos: int, language: QuoteLanguage, before_closing: bool) -> str:
    paragraph = f"{LOGO_TOO_SMALL[language][min(logos, 2) - 1]} {VECTOR_DATA_NEEDED[language]}"
    paragraphs = re.split(r"\n[ \t]*\n", body.strip())
    place = len(paragraphs) - 1
    if before_closing and place > 2 and not LIST_PARAGRAPH.match(paragraphs[place - 1]):
        place -= 1
    return "\n\n".join([*paragraphs[:place], paragraph, *paragraphs[place:]])
