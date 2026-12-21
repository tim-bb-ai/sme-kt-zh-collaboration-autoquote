import html
import re
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formataddr

from auto_quote.mail.reader import IncomingMail, html_to_text
from auto_quote.mail.writer import OutgoingAttachment
from auto_quote.models.quote import QuoteLanguage


# The reply to the customer as Outlook writes one (Tim, 15.12.2026): the text, the signature, then the customer's mail under its header
# block (Von, Gesendet, An, Betreff). Opened, it only needs to be sent. The font is the one of bb's own mails (Tim, 21.12.2026).
TEXT_STYLE = 'font-size:9.5pt;font-family:"Verdana",sans-serif'
HEADER_BLOCK_STYLE = "border:none;border-top:solid #E1E1E1 1.0pt;padding:3.0pt 0cm 0cm 0cm"
SIGNATURE_CID_PREFIX = "signatur-"
_STYLE = re.compile(r"<style\b.*?</style>", re.IGNORECASE | re.DOTALL)
_SCRIPT = re.compile(r"<script\b.*?</script>", re.IGNORECASE | re.DOTALL)
_BODY = re.compile(r"<body\b[^>]*>(.*?)(?:</body>|\Z)", re.IGNORECASE | re.DOTALL)
# Pictures of the customer's mail (their logo, their signature) stay out: only the quote is attached (Tim, 21.12.2026).
_PICTURES = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
# Word writes a picture twice: in its own drawing format, inside a conditional comment, and as a normal picture for everyone else.
# Outlook lists the first one as an attachment, so only the normal picture stays (Tim, 21.12.2026).
_WORD_DRAWINGS = re.compile(
    r"<!--\[if[^\]]*\]>(?!<!-->).*?<!\[endif\]-->|<v:shape\b.*?</v:shape>|<!\[if[^>]*>|<!\[endif\]>|(?<=\s)v:shapes=(?:\"[^\"]*\"|'[^']*')",
    re.IGNORECASE | re.DOTALL,
)
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
_DOCUMENT_TAGS = re.compile(r"<!doctype[^>]*>|</?(?:html|body|meta|base|link|title)\b[^>]*>|<head\b.*?</head>", re.IGNORECASE | re.DOTALL)


@dataclass
class InlineImage:
    content_id: str
    content_type: str
    data: bytes


# The salesperson's signature: as their own Outlook mail has it, or the lines of the staff list.
@dataclass
class Signature:
    html: str
    text: str
    styles: str = ""
    images: list[InlineImage] = field(default_factory=list)


@dataclass
class _HeaderWords:
    sender: str
    sent: str
    to: str
    subject: str
    weekdays: tuple[str, ...]
    months: tuple[str, ...]
    date_format: str


_WORDS = {
    QuoteLanguage.GERMAN: _HeaderWords(
        "Von",
        "Gesendet",
        "An",
        "Betreff",
        ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
        ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"),
        "{weekday}, {day}. {month} {year} {time}",
    ),
    QuoteLanguage.ENGLISH: _HeaderWords(
        "From",
        "Sent",
        "To",
        "Subject",
        ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
        ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"),
        "{weekday}, {day} {month} {year} {time}",
    ),
    QuoteLanguage.FRENCH: _HeaderWords(
        "De",
        "Envoyé",
        "À",
        "Objet",
        ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"),
        ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"),
        "{weekday} {day} {month} {year} {time}",
    ),
    QuoteLanguage.ITALIAN: _HeaderWords(
        "Da",
        "Inviato",
        "A",
        "Oggetto",
        ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"),
        (
            "gennaio",
            "febbraio",
            "marzo",
            "aprile",
            "maggio",
            "giugno",
            "luglio",
            "agosto",
            "settembre",
            "ottobre",
            "novembre",
            "dicembre",
        ),
        "{weekday} {day} {month} {year} {time}",
    ),
}


# original is the customer's mail the reply answers; None (e.g. a request typed in) leaves the quotation out. The customer's own
# attachments and pictures stay out.
def build_reply_eml(
    to_name: str,
    to_email: str,
    subject: str,
    body: str,
    attachments: list[OutgoingAttachment],
    signature: Signature | None,
    original: IncomingMail | None,
    language: QuoteLanguage,
) -> bytes:
    message = EmailMessage()
    message["X-Unsent"] = "1"
    if to_email:
        message["To"] = formataddr((to_name, to_email)) if to_name else to_email
    message["Subject"] = subject
    if original is not None and original.message_id:
        message["In-Reply-To"] = original.message_id
        message["References"] = " ".join([*original.references, original.message_id])

    text = body.strip()
    styles = ""
    content = _paragraphs(text)
    images: list[InlineImage] = []
    if signature is not None:
        text += "\n\n" + signature.text.strip()
        styles += signature.styles
        content += _empty_line() + signature.html
        images += signature.images
    if original is not None:
        header = _header_lines(original, language)
        text += "\n\n" + "\n".join(f"{label}: {value}" for label, value in header) + "\n\n" + original.body
        original_styles, original_html = _document_parts(original.html_body)
        styles += original_styles
        original_html = _PICTURES.sub("", _WORD_DRAWINGS.sub("", original_html))
        content += _empty_line() + _header_block(header) + _empty_line() + (original_html or _paragraphs(original.body))

    message.set_content(text + "\n", charset="utf-8")
    message.add_alternative(
        f'<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8">{styles}</head><body>{content}</body></html>',
        subtype="html",
        charset="utf-8",
        cte="quoted-printable",
    )
    html_part = message.get_body(("html",))
    assert isinstance(html_part, EmailMessage)
    for image in images:
        maintype, _, subtype = image.content_type.partition("/")
        html_part.add_related(
            image.data,
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            cid=f"<{image.content_id}>",
            disposition="inline",
        )
    for attachment in attachments:
        maintype, _, subtype = attachment.content_type.partition("/")
        message.add_attachment(attachment.data, maintype=maintype, subtype=subtype or "octet-stream", filename=attachment.file_name)
    # Lines end with CR LF, as the mail standard asks: with LF alone, Outlook drops a letter at each wrapped line and loses the pictures.
    return message.as_bytes(policy=SMTP)


# The signature out of a mail saved from the person's own Outlook: a new, empty mail that holds nothing but the signature.
def signature_from_mail(mail: IncomingMail) -> Signature:
    styles, content = _document_parts(mail.html_body)
    content = _WORD_DRAWINGS.sub("", content)
    images = []
    for item in mail.attachments:
        if item.content_id and f"cid:{item.content_id}" in content:
            # Its own names, so that a picture of the customer's mail never takes their place.
            content = content.replace(f"cid:{item.content_id}", f"cid:{SIGNATURE_CID_PREFIX}{item.content_id}")
            images.append(InlineImage(f"{SIGNATURE_CID_PREFIX}{item.content_id}", item.content_type, item.data))
    return Signature(html=content or _paragraphs(mail.body), text=mail.body or html_to_text(content), styles=styles, images=images)


# The company's signature with the salesperson's own details: a mail with the signature in which {{name}}, {{function}}, {{phone}},
# {{phone_link}} and {{email}} stand where these go.
def signature_from_template(mail: IncomingMail, details: dict[str, str]) -> Signature:
    signature = signature_from_mail(mail)
    details = {**details, "phone_link": re.sub(r"[^\d+]", "", details.get("phone", ""))}
    signature.html = _PLACEHOLDER.sub(lambda match: html.escape(details.get(match.group(1), "")), signature.html)
    signature.text = _PLACEHOLDER.sub(lambda match: details.get(match.group(1), ""), signature.text)
    return signature


def signature_from_lines(lines: list[str]) -> Signature:
    text = "\n".join(line for line in lines if line.strip())
    return Signature(html=_paragraphs(text), text=text)


def _header_lines(original: IncomingMail, language: QuoteLanguage) -> list[tuple[str, str]]:
    words = _WORDS[language]
    name, address = original.sender_name.strip(), original.sender_email.strip()
    sender = f"{name} <{address}>" if name and name != address else address
    lines = [
        (words.sender, sender),
        (words.sent, _sent_at(original.sent_at, words) if original.sent_at is not None else ""),
        (words.to, "; ".join(original.recipients)),
        (words.subject, original.subject.strip()),
    ]
    return [(label, value) for label, value in lines if value]


def _sent_at(sent_at: datetime, words: _HeaderWords) -> str:
    local = sent_at.astimezone()
    return words.date_format.format(
        weekday=words.weekdays[local.weekday()],
        day=local.day,
        month=words.months[local.month - 1],
        year=local.year,
        time=f"{local:%H:%M}",
    )


def _header_block(lines: list[tuple[str, str]]) -> str:
    rows = "<br>".join(f"<b>{html.escape(label)}:</b> {html.escape(value)}" for label, value in lines)
    style = 'font-size:11.0pt;font-family:"Calibri",sans-serif'
    return f"<div style='{HEADER_BLOCK_STYLE}'><p class=MsoNormal style='margin:0'><span style='{style}'>{rows}</span></p></div>"


# Each line is its own paragraph, an empty line an empty one, as Outlook writes a mail.
def _paragraphs(text: str) -> str:
    return "".join(_line(line) if line.strip() else _empty_line() for line in text.splitlines())


def _line(line: str) -> str:
    return f"<p class=MsoNormal style='margin:0'><span style='{TEXT_STYLE}'>{html.escape(line.rstrip())}</span></p>"


def _empty_line() -> str:
    return f"<p class=MsoNormal style='margin:0'><span style='{TEXT_STYLE}'>&nbsp;</span></p>"


# The style sheets of an HTML mail and the content of its body, so that it fits into the reply's own document.
def _document_parts(document: str) -> tuple[str, str]:
    document = _SCRIPT.sub("", document)
    styles = "".join(_STYLE.findall(document))
    document = _STYLE.sub("", document)
    found = _BODY.search(document)
    content = _DOCUMENT_TAGS.sub("", found.group(1) if found else document).strip()
    return styles, f"<div>{content}</div>" if content else ""
