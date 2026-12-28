import json
import sys

from auto_quote.documents.reader.document_reader import DocumentType
from auto_quote.documents.reader.sandbox import give_up_rights
from auto_quote.utils.untrusted import check_archive


# The program that reads one file, see isolated.py: the file comes in on the standard input, its text goes out on the standard output.
# Only the reader that is needed is loaded. A logo picture gives its print colours as JSON.
EXCEL = "excel"
PICTURE = "picture"


def read(kind: str, content: bytes) -> str:
    if kind == DocumentType.PDF:
        from auto_quote.documents.reader.pdf import PDFDocumentReader

        return PDFDocumentReader().read_text(content)
    if kind == PICTURE:
        from auto_quote.mail.logo_colours import count_picture_colours

        return json.dumps(count_picture_colours(content))
    check_archive(content)
    if kind == DocumentType.DOCX:
        from auto_quote.documents.reader.docx import DOCXDocumentReader

        return DOCXDocumentReader().read_text(content)
    if kind == EXCEL:
        from auto_quote.documents.reader.excel import read_excel

        return read_excel(content)
    raise ValueError(f"No reader for {kind}")


def main(kind: str) -> None:
    give_up_rights()
    text = read(kind, sys.stdin.buffer.read())
    sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))
