import re

from auto_quote.models.extraction import ExtractedField, FieldStatus, ReplyLanguage
from auto_quote.models.follow_up_configuration import FollowUpConfigurationInput
from auto_quote.models.quote import Quote
from auto_quote.models.quote_draft import addressed_contact
from auto_quote.utils.extraction_prompt import format_understood_fields


REPLY_INSTRUCTION = "Write a reply to the customer message below."
# A quote the salesperson started empty (Tim, 24.12.2026): the request came by phone or in person, so there is no message to answer.
NO_MESSAGE_INSTRUCTION = (
    "Write the email that brings the customer our quote. The customer did not write an email (they asked by phone or in person), so there "
    "is no message to answer: thank them for the request without saying how it came, and add no wish they would have had."
)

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
# How the reply reads (Tim, 21.12.2026: the first ones retold the request and sounded stiff). Applies to every reply with a quote.
QUOTE_STYLE_INSTRUCTION = """Write it the way an experienced salesperson answers a customer personally: friendly, clear and concrete, in short
sentences. Between 40 and 90 words without greeting and closing. Use the polite form (in German «Sie», Swiss spelling with «ss»). No dashes.
The email has these paragraphs, with a blank line between them:
1. The greeting with the customer's name and without a comma, e.g. «Guten Tag Frau Muster».
2. Thanks for the request, and that the quote is attached. Name each kind of article once with its noun as the quote has it, in the plural
(«USB-Sticks», not «Sticks mit USB»); leave out brand, model, material, colours, print and quantities. Do not retell the request.
3. Only when the quote differs from the request: what is different and why, in one or two sentences, without «Bitte beachten Sie».
4. Only when the customer asks for graphic proposals or samples: one sentence that we gladly take care of it, without a date.
5. One closing sentence: the customer is welcome to get in touch with questions or changes.
Never write that a wish or a question was «noted», «aufgenommen» or «berücksichtigt». Leave out a question of the customer that the details do
not answer; the salesperson adds the answer.
Stay close to the wording of this example, which is for other articles:
Guten Tag Herr Muster

Vielen Dank für Ihre Anfrage. Im Anhang finden Sie unsere Offerte für die Trinkflaschen und die Notizbücher.

Die Notizbücher sind erst ab 100 Stück erhältlich. Darum haben wir diese Menge statt der gewünschten 80 Stück offeriert.

Die Muster organisieren wir gerne für Sie.

Haben Sie Fragen oder möchten Sie etwas anpassen? Melden Sie sich einfach bei mir.

Freundliche Grüsse"""
QUOTE_ARTICLES_INSTRUCTION = (
    "These articles are on the attached quote, also where the customer describes them in other words. Never write that one of them is "
    "missing or not included:"
)
# Where the quote differs from the request (e.g. the shop's minimum quantity, Tim 10.12.2026): the customer must read it in the mail.
QUOTE_NOTES_INSTRUCTION = "The quote differs from the request here; tell the customer in paragraph 3:"
# What is still open although the quote goes out, e.g. the sizes of a textile (Tim, 28.12.2026).
QUOTE_QUESTIONS_INSTRUCTION = (
    "We still need this from the customer. Ask for it in a short paragraph of its own before the closing sentence, and say that the "
    "customer can send it with the order:"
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
    # The articles on the quote, when the salesperson worked on it; the request alone does not tell which of them are on it.
    articles: list[str] | None = None,
    # What the reply with the quote asks the customer, and what it tells beyond the quote's own notes.
    questions: list[str] | None = None,
    notes: list[str] | None = None,
) -> str:
    understood_lines = format_understood_fields(extracted_fields)
    task = (
        _build_missing_information_task(instructions=configuration.missing_information_instructions, missing_fields=missing_fields)
        if missing_fields
        else _build_quote_task(
            instructions=configuration.quote_instructions,
            quote=quote,
            articles=articles or [],
            questions=questions or [],
            more_notes=notes or [],
        )
    )

    if not message.strip():
        # Without a message there is no language to follow: the texts are German, the output translates them.
        language = ReplyLanguage.GERMAN if reply_language == ReplyLanguage.SAME_AS_MESSAGE else reply_language
        return (
            f"{NO_MESSAGE_INSTRUCTION}\n\n"
            f"{task}\n\n"
            f"{_describe_recipient(quote)}\n\n"
            f"Write the email in {REPLY_LANGUAGE_INSTRUCTIONS[language]}. {SIGN_OFF_INSTRUCTION}"
        )

    return (
        f"{REPLY_INSTRUCTION}\n\n"
        f"{task}\n\n"
        f"What we understood:\n{understood_lines or '- Nothing yet'}\n\n"
        f"Write the reply in {REPLY_LANGUAGE_INSTRUCTIONS[reply_language]}. {SIGN_OFF_INSTRUCTION}\n\n"
        f"Customer message:\n<message>\n{message}\n</message>"
    )


def _describe_recipient(quote: Quote | None) -> str:
    contact = addressed_contact(quote.contact, quote.salutation).strip() if quote is not None else ""
    if not contact:
        return "The contact's name is not known: greet with «Guten Tag»."
    return f"The email goes to: {contact}"


def _build_missing_information_task(instructions: str, missing_fields: list[ExtractedField]) -> str:
    missing_lines = "\n".join(_describe_missing_field(field) for field in missing_fields)
    return f"{instructions}\n{missing_lines}"


def _describe_missing_field(field: ExtractedField) -> str:
    if field.status == FieldStatus.PARTIAL:
        return f"- {field.label} (they only said “{field.value}”, we need it precisely)"
    return f"- {field.label}"


def _build_quote_task(instructions: str, quote: Quote | None, articles: list[str], questions: list[str], more_notes: list[str]) -> str:
    quote_summary = f"\nAttached quote: {quote.title}." if quote is not None else ""
    if articles:
        quote_summary += f"\n{QUOTE_ARTICLES_INSTRUCTION}\n" + "\n".join(f"- {article}" for article in articles)
    all_notes = [*(quote.customer_notes if quote is not None else []), *more_notes]
    notes = ""
    if all_notes:
        notes = f"\n{QUOTE_NOTES_INSTRUCTION}\n" + "\n".join(f"- {note}" for note in all_notes)
    if questions:
        notes += f"\n{QUOTE_QUESTIONS_INSTRUCTION}\n" + "\n".join(f"- {question}" for question in questions)
    return f"{instructions}\n{QUOTE_ATTACHMENT_INSTRUCTION}{quote_summary}{notes}\n\n{QUOTE_STYLE_INSTRUCTION}"


# Takes out placeholder lines for a name or signature, so a reply never goes out with “[Sender name]” in it.
def remove_placeholder_lines(text: str) -> str:
    cleaned = PLACEHOLDER_LINE.sub("", text)
    return BLANK_LINES.sub("\n\n", cleaned).strip()
