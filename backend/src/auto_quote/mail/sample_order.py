import html
import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr
from urllib.parse import quote

from pydantic import BaseModel

from auto_quote.mail.placeholders import fill_html_placeholders, fill_placeholders


# The sample order to the company's sample store (Tim, 14.12.2026): the store's own mail template (an Outlook draft saved as .eml, kept
# only in the local data folder because it names the people) with a table of one header row and one empty row. Each sample gets a
# copy of the empty row; the rest of the mail (greeting, signature, its images) stays as the template has it.
EMPTY_CELL = "<o:p>&nbsp;</o:p>"
_TABLE = re.compile(r"<table\b.*?</table>", re.IGNORECASE | re.DOTALL)
_ROW = re.compile(r"<tr\b.*?</tr>", re.IGNORECASE | re.DOTALL)
_PLAIN_EMPTY_LINE = re.compile(r"^\s*$")
LAST_COLUMN = "express"
# Windows hands a longer mailto link to the mail program cut off or not at all.
MAX_MAILTO_LENGTH = 2000


# One sample as the template's columns have it: supplier number, quantity, link (shop or maker), colour, the salesperson's short sign,
# customer or quote number, and the three ways of sending (collected, at once, express) marked with «x».
class SampleRow(BaseModel):
    supplier: str = ""
    quantity: str = ""
    link: str = ""
    colour: str = ""
    staff: str = ""
    reference: str = ""
    collector: str = ""
    immediate: str = ""
    express: str = ""

    def cells(self) -> list[str]:
        return [
            self.supplier,
            self.quantity,
            self.link,
            self.colour,
            self.staff,
            self.reference,
            self.collector,
            self.immediate,
            self.express,
        ]


class SampleOrderTemplateError(Exception):
    pass


# The template with the rows filled in and the subject set; without rows the table stays empty (for the salesperson to fill). The closing
# and the signature carry the quote's salesperson (Tim, 21.12.2026), from the details of person_details.
def fill_sample_order(template: bytes, rows: list[SampleRow], subject: str = "", sender: dict[str, str] | None = None) -> bytes:
    message = BytesParser(policy=policy.default).parsebytes(template)
    assert isinstance(message, EmailMessage)
    if subject:
        del message["Subject"]
        message["Subject"] = subject
    if "X-Unsent" not in message:
        message["X-Unsent"] = "1"
    for part in message.walk():
        if part.get_content_type() == "text/html":
            text = fill_html_placeholders(part.get_content(), sender or {})
            part.set_content(_fill_html(text, rows) if rows else text, subtype="html", charset="utf-8", cte="quoted-printable")
        elif part.get_content_type() == "text/plain":
            text = fill_placeholders(part.get_content(), sender or {})
            part.set_content(_fill_plain(text, rows) if rows else text, charset="utf-8", cte="quoted-printable")
    return message.as_bytes(policy=policy.SMTP)


# The first table whose last row is empty in every cell: that row is copied once per sample, each empty cell filled in turn.
def _fill_html(text: str, rows: list[SampleRow]) -> str:
    for table in _TABLE.finditer(text):
        table_rows = _ROW.findall(table.group(0))
        if len(table_rows) < 2:
            continue
        empty = table_rows[-1]
        if empty.count(EMPTY_CELL) != len(SampleRow().cells()):
            continue
        filled = "".join(_filled_row(empty, row) for row in rows)
        new_table = table.group(0).replace(empty, filled, 1)
        return text[: table.start()] + new_table + text[table.end() :]
    raise SampleOrderTemplateError("Die Mustervorlage hat keine Tabelle mit einer leeren Zeile für die Muster.")


# Each value goes into its own column's empty cell; an empty value leaves that cell empty (filling by position, so a value never slips
# into an earlier empty column).
def _filled_row(empty: str, row: SampleRow) -> str:
    parts = empty.split(EMPTY_CELL)
    values = row.cells()
    return parts[0] + "".join(_cell(value) + part for value, part in zip(values, parts[1:], strict=True))


def _cell(value: str) -> str:
    if not value:
        return EMPTY_CELL
    if value.startswith(("http://", "https://")):
        link = html.escape(value, quote=True)
        return f'<a href="{link}">{html.escape(value)}</a>'
    return html.escape(value)


# The plain text part lists the cells one per line: the empty row's lines after the header become the samples' values.
def _fill_plain(text: str, rows: list[SampleRow]) -> str:
    lines = text.splitlines()
    width = len(SampleRow().cells())
    header_end = next((index for index, line in enumerate(lines) if line.strip().casefold() == LAST_COLUMN), None)
    if header_end is None:
        return text
    empty = lines[header_end + 1 : header_end + 1 + width]
    if len(empty) < width or not all(_PLAIN_EMPTY_LINE.match(line) for line in empty):
        return text
    values = [value or " " for row in rows for value in row.cells()]
    return "\n".join([*lines[: header_end + 1], *values, *lines[header_end + 1 + width :]]) + "\n"


# The sample order as a mailto link (Tim, 15.12.2026): it opens as a new mail in the salesperson's mail program, with their own
# signature. The address, the words before and the closing come from the store's template. A link holds plain text only, so each sample
# is a block of lines instead of a table row; without rows one empty block is there to fill in. "" when the link would be too long.
def sample_order_mailto(template: bytes, rows: list[SampleRow], subject: str, sender: dict[str, str] | None = None) -> str:
    message = BytesParser(policy=policy.default).parsebytes(template)
    assert isinstance(message, EmailMessage)
    plain = message.get_body(("plain",))
    intro, closing = _words_around_table(fill_placeholders(plain.get_content(), sender or {}) if plain is not None else "")
    blocks = [_text_block(row, index) for index, row in enumerate(rows or [SampleRow()], start=1)]
    body = "\n\n".join(part for part in [intro, *blocks, closing] if part)
    address = parseaddr(str(message.get("To", "")))[1]
    link = f"mailto:{quote(address, safe='@')}?subject={_encoded(subject)}&body={_encoded(body)}"
    return link if len(link) <= MAX_MAILTO_LENGTH else ""


def _encoded(text: str) -> str:
    return quote(text.replace("\n", "\r\n"), safe="/:")


def _text_block(row: SampleRow, number: int) -> str:
    sending = [(row.collector, "Sammler"), (row.immediate, "Sofort"), (row.express, "Express")]
    lines = [
        ("Lief.Nr.", row.supplier),
        ("Menge", row.quantity),
        ("Link", row.link),
        ("Farbe", row.colour),
        ("Mitarbeiter", row.staff),
        ("Kd.Nr./Offerte", row.reference),
        ("Versand", next((name for mark, name in sending if mark), "")),
    ]
    return "\n".join([f"Muster {number}", *(f"{label}: {value}".rstrip() for label, value in lines)])


# The template's text before its table, and its closing up to the signature (two empty lines), which the mail program adds itself.
def _words_around_table(text: str) -> tuple[str, str]:
    lines = [line.replace("\xa0", " ").strip() for line in text.splitlines()]
    header_end = next((index for index, line in enumerate(lines) if line.casefold() == LAST_COLUMN), None)
    if header_end is None:
        return "", ""
    width = len(SampleRow().cells())
    intro = "\n".join(lines[: max(0, header_end + 1 - width)]).strip()
    closing = "\n".join(lines[header_end + 1 + width :]).strip()
    return intro, closing.split("\n\n\n")[0].strip()
