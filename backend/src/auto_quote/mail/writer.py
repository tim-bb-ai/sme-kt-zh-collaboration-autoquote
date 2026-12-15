import re
from dataclasses import dataclass


# The subject line as the model writes it, also when the reply was translated (Objet, Oggetto; French puts a space before the colon).
SUBJECT_LINE = re.compile(r"^(subject|betreff|objet|oggetto)\s*:", re.IGNORECASE)
REPLY_PREFIX = "AW: "


@dataclass
class OutgoingAttachment:
    file_name: str
    content_type: str
    data: bytes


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
