import re

from auto_quote.models.extraction import ExtractedField, FieldStatus, ReplyLanguage
from auto_quote.models.follow_up_configuration import FollowUpConfigurationInput
from auto_quote.models.quote import Quote
from auto_quote.utils.extraction_prompt import format_understood_fields


REPLY_INSTRUCTION = "Write a reply to the customer message below."

# The salesperson sends the reply from Outlook, which adds their own signature (Tim, 30.11.2026: no signature in the mail). So the
# mail ends with the greeting; this stays out of the editable configuration.
SIGN_OFF_INSTRUCTION = (
    "End the email with the usual closing greeting of a business email in its language (e.g. “Freundliche Grüsse”, “Kind regards”, "
    "“Meilleures salutations”, “Cordiali saluti”) and nothing after it: no name, no company, no signature and no placeholder."
)

# A line that is only a placeholder for a name or signature, e.g. “[Sender name]” or “[Ihr Name]”, from replies written before
# the mail went out without a signature.
PLACEHOLDER_LINE = re.compile(r"^[ \t]*\[[^\]\n]{1,40}\][ \t]*$", re.MULTILINE)
BLANK_LINES = re.compile(r"\n{3,}")

# The quote is sent as a PDF next to the email, so this stays out of the editable configuration.
QUOTE_ATTACHMENT_INSTRUCTION = "Mention that the quote is attached as a PDF. Do not list its lines or prices."
# Where the quote differs from the request (e.g. the shop's minimum quantity, Tim 10.12.2026): the customer must read it in the mail.
QUOTE_NOTES_INSTRUCTION = (
    "In a short paragraph of its own, tell the customer clearly and in a friendly way where the quote differs from the request:"
)

REPLY_LANGUAGE_INSTRUCTIONS: dict[ReplyLanguage, str] = {
    ReplyLanguage.SAME_AS_MESSAGE: "the same language as the customer message",
    ReplyLanguage.ENGLISH: "English",
    ReplyLanguage.FRENCH: "French",
    ReplyLanguage.GERMAN: "German",
    ReplyLanguage.ITALIAN: "Italian",
}


def build_follow_up_prompt(
    configuration: FollowUpConfigurationInput,
    message: str,
    extracted_fields: list[ExtractedField],
    missing_fields: list[ExtractedField],
    reply_language: ReplyLanguage,
    quote: Quote | None,
) -> str:
    understood_lines = format_understood_fields(extracted_fields)
    task = (
        _build_missing_information_task(instructions=configuration.missing_information_instructions, missing_fields=missing_fields)
        if missing_fields
        else _build_quote_task(instructions=configuration.quote_instructions, quote=quote)
    )

    return (
        f"{REPLY_INSTRUCTION}\n\n"
        f"{task}\n\n"
        f"What we understood:\n{understood_lines or '- Nothing yet'}\n\n"
        f"Write the reply in {REPLY_LANGUAGE_INSTRUCTIONS[reply_language]}. {SIGN_OFF_INSTRUCTION}\n\n"
        f"Customer message:\n<message>\n{message}\n</message>"
    )


def _build_missing_information_task(instructions: str, missing_fields: list[ExtractedField]) -> str:
    missing_lines = "\n".join(_describe_missing_field(field) for field in missing_fields)
    return f"{instructions}\n{missing_lines}"


def _describe_missing_field(field: ExtractedField) -> str:
    if field.status == FieldStatus.PARTIAL:
        return f"- {field.label} (they only said “{field.value}”, we need it precisely)"
    return f"- {field.label}"


def _build_quote_task(instructions: str, quote: Quote | None) -> str:
    quote_summary = f"\nAttached quote: {quote.title}." if quote is not None else ""
    notes = ""
    if quote is not None and quote.customer_notes:
        notes = f"\n{QUOTE_NOTES_INSTRUCTION}\n" + "\n".join(f"- {note}" for note in quote.customer_notes)
    return f"{instructions}\n{QUOTE_ATTACHMENT_INSTRUCTION}{quote_summary}{notes}"


# Takes out placeholder lines for a name or signature, so a reply never goes out with “[Sender name]” in it.
def remove_placeholder_lines(text: str) -> str:
    cleaned = PLACEHOLDER_LINE.sub("", text)
    return BLANK_LINES.sub("\n\n", cleaned).strip()
