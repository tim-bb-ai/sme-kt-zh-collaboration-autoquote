import re
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr


# The subject line as the model writes it, also when the reply was translated (Objet, Oggetto; French puts a space before the colon).
SUBJECT_LINE = re.compile(r"^(subject|betreff|objet|oggetto)\s*:", re.IGNORECASE)
REPLY_PREFIX = "AW: "


@dataclass
class OutgoingAttachment:
    file_name: str
    content_type: str
    data: bytes


# A mail draft as .eml: Outlook opens it as a new, unsent mail (X-Unsent), so the salesperson checks it and sends it from their own
# account. The sender is left out on purpose; Outlook fills in the account it opens the draft with.
def build_draft_eml(
    to_name: str, to_email: str, subject: str, body: str, attachments: list[OutgoingAttachment], in_reply_to: str = ""
) -> bytes:
    message = EmailMessage()
    message["X-Unsent"] = "1"
    if to_email:
        message["To"] = formataddr((to_name, to_email)) if to_name else to_email
    message["Subject"] = subject
    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
        message["References"] = in_reply_to
    message.set_content(body, charset="utf-8")
    for attachment in attachments:
        maintype, _, subtype = attachment.content_type.partition("/")
        message.add_attachment(attachment.data, maintype=maintype, subtype=subtype or "octet-stream", filename=attachment.file_name)
    return message.as_bytes()


# The model writes the reply as "Subject: …" followed by the text; the subject line becomes the mail's subject.
def split_subject(text: str) -> tuple[str, str]:
    lines = text.strip().splitlines()
    if lines and SUBJECT_LINE.match(lines[0].strip()):
        subject = lines[0].split(":", 1)[1].strip()
        return subject, "\n".join(lines[1:]).strip() + "\n"
    return "", text.strip() + "\n"


def reply_subject(original_subject: str, fallback: str, prefix: str = REPLY_PREFIX) -> str:
    subject = original_subject.strip()
    if not subject:
        return fallback
    return subject if subject.lower().startswith(("aw:", "re:", "r:")) else prefix + subject
