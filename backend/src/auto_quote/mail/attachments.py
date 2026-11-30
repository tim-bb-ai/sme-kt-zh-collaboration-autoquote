import re
from io import BytesIO
from pathlib import PurePath

from openpyxl import load_workbook

from auto_quote.documents.reader.document_reader import DocumentReader, DocumentType, get_document_type
from auto_quote.models.received_mail import AttachmentCategory


# Reading and first sorting of mail attachments, without the model. What the rules cannot decide is left to the model
# (see MailRequestController).

EXCEL_EXTENSIONS = {".xlsx", ".xlsm"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
VECTOR_EXTENSIONS = {".ai", ".eps", ".svg", ".cdr"}
IGNORED_EXTENSIONS = {".ics", ".vcf", ".p7s", ".p7m"}
# Images below this size are signature pictures and icons, not product photos or logos to print.
SMALL_IMAGE_BYTES = 20_000
# Outlook names pictures pasted into the mail text image001.png, image002.jpg, ...
PASTED_IMAGE = re.compile(r"^image\d{3}\.(png|jpe?g|gif)$", re.IGNORECASE)
MAX_EXCEL_ROWS = 400


def classify_by_rule(file_name: str, size: int, inline: bool) -> tuple[AttachmentCategory, str] | None:
    extension = PurePath(file_name).suffix.lower()
    name = file_name.lower()
    if extension in IGNORED_EXTENSIONS:
        return AttachmentCategory.IRRELEVANT, "Kalender, Visitenkarte oder Signatur"
    if extension in VECTOR_EXTENSIONS:
        return AttachmentCategory.LOGO, "Vektordatei, wie sie für Logos gebraucht wird"
    if "logo" in name and (extension in IMAGE_EXTENSIONS or extension == ".pdf"):
        return AttachmentCategory.LOGO, "«Logo» im Dateinamen"
    if extension in IMAGE_EXTENSIONS:
        if inline:
            return AttachmentCategory.IRRELEVANT, "Bild im Mailtext, vermutlich Signatur"
        if PASTED_IMAGE.match(file_name):
            return AttachmentCategory.IRRELEVANT, "eingefügtes Bild aus dem Mailtext"
        if size < SMALL_IMAGE_BYTES:
            return AttachmentCategory.IRRELEVANT, "kleines Bild, vermutlich Signatur oder Symbol"
    return None


def is_image(file_name: str) -> bool:
    return PurePath(file_name).suffix.lower() in IMAGE_EXTENSIONS | VECTOR_EXTENSIONS


# Plain text of an attachment, or None when it holds no readable text (images, scans, unknown types).
def read_attachment_text(file_name: str, data: bytes, document_readers: dict[DocumentType, DocumentReader]) -> str | None:
    extension = PurePath(file_name).suffix.lower()
    try:
        if extension in EXCEL_EXTENSIONS:
            return _read_excel(data) or None
        document_type = get_document_type(file_name)
        if document_type is None or document_type not in document_readers:
            return None
        return document_readers[document_type].read_text(data) or None
    except Exception:
        return None


def _read_excel(data: bytes) -> str:
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    parts = []
    for sheet in workbook.worksheets:
        rows = []
        for row in sheet.iter_rows(max_row=MAX_EXCEL_ROWS, values_only=True):
            values = [str(value) for value in row if value is not None and str(value).strip()]
            if values:
                rows.append(" | ".join(values))
        if rows:
            parts.append(f"[{sheet.title}]\n" + "\n".join(rows))
    workbook.close()
    return "\n\n".join(parts).strip()


def safe_file_name(file_name: str) -> str:
    name = re.sub(r"[^\w.\- ]", "_", PurePath(file_name).name).strip(" .")
    return name[:120] or "Anhang"
