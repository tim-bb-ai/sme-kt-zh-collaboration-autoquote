import email
import email.policy
import html
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import getaddresses, parseaddr
from pathlib import Path, PurePath

from auto_quote.utils.markup import drop_elements, drop_tags
from auto_quote.utils.untrusted import MAX_HTML_CHARS, tame_line, tame_text


# Reads a customer mail as Outlook saves it (.msg, dragged from Outlook) or as a standard mail file (.eml): sender, subject, date,
# text and every attachment with its bytes. Embedded mails come as text attachments.

MAIL_EXTENSIONS = {".msg", ".eml"}
# Stands for the end of a table cell while the tags of a mail are taken out; several in a row are empty cells.
_CELL_END = "\ue000"
_EMPTY_CELLS = re.compile(rf"\s*{_CELL_END}[\s{_CELL_END}]*")
_MESSAGE_ID = re.compile(r"<[^<>\s]+>")
# Mails of the conversation named in the reply's header; a real one has a few dozen at most.
MAX_REFERENCES = 50


class MailReadError(Exception):
    pass


@dataclass
class IncomingAttachment:
    file_name: str
    content_type: str
    data: bytes
    # Shown inside the mail text (e.g. a signature image referenced by its content id), not attached as a file.
    inline: bool = False
    # How the mail's HTML names it (cid:…), without brackets.
    content_id: str = ""


@dataclass
class IncomingMail:
    subject: str
    sender_name: str
    sender_email: str
    recipients: list[str]
    sent_at: datetime | None
    body: str
    message_id: str
    attachments: list[IncomingAttachment] = field(default_factory=list)
    # The mail as it was formatted, "" for a plain text mail, and the mails before it in the conversation.
    html_body: str = ""
    references: list[str] = field(default_factory=list)


# The mail with every text brought to a sensible length, see utils/untrusted.py.
def read_mail(file_name: str, data: bytes) -> IncomingMail:
    mail = _read_mail(file_name, data)
    mail.subject, mail.sender_name = tame_line(mail.subject), tame_line(mail.sender_name)
    mail.sender_email, mail.message_id = tame_line(mail.sender_email), tame_line(mail.message_id)
    mail.recipients = [tame_line(recipient) for recipient in mail.recipients]
    mail.body = tame_text(mail.body)
    mail.references = [tame_line(reference) for reference in mail.references[-MAX_REFERENCES:]]
    for attachment in mail.attachments:
        attachment.file_name, attachment.content_type = tame_line(attachment.file_name), tame_line(attachment.content_type)
    return mail


def _read_mail(file_name: str, data: bytes) -> IncomingMail:
    extension = PurePath(file_name).suffix.lower()
    try:
        if extension == ".msg":
            return _read_msg(data)
        if extension == ".eml":
            return _read_eml(data)
    except MailReadError:
        raise
    except Exception as e:
        raise MailReadError(f"The mail {file_name} cannot be read: {e}") from e
    raise MailReadError(f"{file_name} is not a mail file (.msg or .eml)")


def _read_msg(data: bytes) -> IncomingMail:
    import extract_msg

    # extract_msg reads from a path; the file is removed right after.
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "mail.msg"
        path.write_bytes(data)
        message = extract_msg.openMsg(str(path))
        try:
            return _from_msg(message)
        finally:
            message.close()


def _from_msg(message) -> IncomingMail:
    html_body = _usable_html(_decode(message.htmlBody)) if getattr(message, "htmlBody", None) else ""
    body = clean_text(message.body or "") or html_to_text(html_body)
    sender_name, sender_email = parseaddr(message.sender or "")
    if not sender_email and getattr(message, "senderEmail", None):
        sender_email = message.senderEmail
    attachments = []
    for attachment in message.attachments:
        name = attachment.longFilename or attachment.shortFilename or attachment.displayName or "Anhang"
        content = attachment.data
        if isinstance(content, bytes):
            content_id = (attachment.cid or "").strip("<>")
            inline = bool(attachment.hidden) or bool(content_id and f"cid:{content_id}" in html_body)
            attachments.append(
                IncomingAttachment(
                    file_name=name, content_type=attachment.mimetype or "", data=content, inline=inline, content_id=content_id
                )
            )
        elif content is not None and hasattr(content, "body"):
            # An attached mail: kept as its text.
            attachments.append(
                IncomingAttachment(
                    file_name=f"{PurePath(name).stem}.txt",
                    content_type="text/plain",
                    data=_embedded_text(content).encode("utf-8"),
                )
            )
    return IncomingMail(
        subject=message.subject or "",
        sender_name=sender_name,
        sender_email=sender_email,
        recipients=[address for _, address in getaddresses([message.to or ""]) if address],
        sent_at=message.date if isinstance(message.date, datetime) else None,
        body=body,
        message_id=(message.messageId or "").strip(),
        attachments=attachments,
        html_body=html_body,
        references=_MESSAGE_ID.findall(str(message.header.get("References", "") or "") if message.header else ""),
    )


def _embedded_text(message) -> str:
    return f"Betreff: {message.subject or ''}\nVon: {message.sender or ''}\n\n{(message.body or '').strip()}"


def _read_eml(data: bytes) -> IncomingMail:
    message = email.message_from_bytes(data, policy=email.policy.default)
    assert isinstance(message, EmailMessage)
    plain = message.get_body(preferencelist=("plain",))
    rich = message.get_body(preferencelist=("html",))
    html_body = _usable_html(rich.get_content()) if rich is not None else ""
    body = clean_text(plain.get_content()) if plain is not None else html_to_text(html_body)
    attachments = []
    for part in message.walk():
        if part.is_multipart() or part in (plain, rich):
            continue
        disposition = part.get_content_disposition()
        file_name = part.get_filename()
        if disposition is None and not file_name:
            continue
        payload = part.get_payload(decode=True) or b""
        content_id = (part.get("Content-ID") or "").strip("<> ")
        inline = disposition == "inline" or bool(content_id and f"cid:{content_id}" in html_body)
        attachments.append(
            IncomingAttachment(
                file_name=file_name or "Anhang", content_type=part.get_content_type(), data=payload, inline=inline, content_id=content_id
            )
        )
    sender_name, sender_email = parseaddr(str(message.get("From", "")))
    sent_at = message.get("Date")
    return IncomingMail(
        subject=str(message.get("Subject", "")),
        sender_name=sender_name,
        sender_email=sender_email,
        recipients=[address for _, address in getaddresses([str(message.get("To", ""))]) if address],
        sent_at=sent_at.datetime if sent_at is not None and hasattr(sent_at, "datetime") else None,
        body=body,
        message_id=str(message.get("Message-ID", "")).strip(),
        attachments=attachments,
        html_body=html_body,
        references=_MESSAGE_ID.findall(str(message.get("References", "") or "")),
    )


# A formatted text of unreasonable size is left out; the plain text of the mail remains.
def _usable_html(document: str) -> str:
    return document if len(document) <= MAX_HTML_CHARS else ""


# Outlook writes empty lines with spaces or non-breaking spaces between the paragraphs; runs of them become one empty line.
def clean_text(text: str) -> str:
    lines = [line.replace("\xa0", " ").rstrip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def html_to_text(text: str) -> str:
    text = drop_elements(text, ("script", "style", "head"))
    # The cells of a table row stay apart: a web form sends «Menge» and «150» as two cells (test request 28.12.2026: «Menge150»).
    text = re.sub(r"(?i)</t[dh]\s*>", f" {_CELL_END} ", text)
    text = re.sub(r"(?i)<br\s*/?>|</(?:p|div|tr|li|h[1-6]|dt|dd|table)\s*>", "\n", text)
    text = drop_tags(text)
    text = html.unescape(text)
    lines = [_EMPTY_CELLS.sub(" | ", " ".join(line.split()).strip(f" {_CELL_END}")) for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _decode(value: bytes | str) -> str:
    if isinstance(value, str):
        return value
    for encoding in ("utf-8", "cp1252"):
        try:
            return value.decode(encoding)
        except UnicodeDecodeError:
            continue
    return value.decode("utf-8", errors="replace")
