import re
import zipfile
from io import BytesIO


# Limits for text and files from outside (mails, attachments, web pages), so that a prepared one cannot stall the tool or fill the
# memory. All of them lie far above what a real request holds.
MAX_TEXT_CHARS = 200_000
MAX_LINE_CHARS = 1_000
MAX_HTML_CHARS = 10_000_000
MAX_UNPACKED_BYTES = 300 * 1024 * 1024
# The text of a Word file is read as a whole, which needs many times its size in memory.
MAX_WORD_PART_BYTES = 30 * 1024 * 1024
MAX_IMAGE_PIXELS = 100_000_000
CUT_NOTE = "\n[… gekürzt]"

# Endless runs of one kind of character make text patterns slow.
_RUNS = (
    (re.compile(r"[^\S\n]{100,}"), 100),
    (re.compile(r"\d{60,}"), 60),
    (re.compile(r"[^\W\d_]{300,}"), 300),
    (re.compile(r"\S{2000,}"), 2000),
)


class UntrustedFileError(Exception):
    pass


def tame_text(text: str) -> str:
    text = text.replace("\x00", "")
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + CUT_NOTE
    for pattern, length in _RUNS:
        text = pattern.sub(lambda match, length=length: match.group(0)[:length], text)
    return text


# A name, an address or a subject: one line of sensible length.
def tame_line(text: str) -> str:
    return tame_text(" ".join(text[:MAX_LINE_CHARS].splitlines()))


# Office files are archives: a small one can unpack to gigabytes.
def check_archive(data: bytes) -> None:
    with zipfile.ZipFile(BytesIO(data)) as archive:
        items = archive.infolist()
        word_parts = [
            item.file_size for item in items if item.filename.lower().startswith("word/") and item.filename.lower().endswith(".xml")
        ]
        too_large = max(word_parts, default=0) > MAX_WORD_PART_BYTES
        if too_large or sum(item.file_size for item in items) > MAX_UNPACKED_BYTES:
            raise UntrustedFileError("The file unpacks to more than the allowed size")
