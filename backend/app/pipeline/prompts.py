from __future__ import annotations

from datetime import date

from ..usecases.config import FieldDef, UseCaseConfig

LANG = {"de": "Deutsch", "en": "Englisch"}


def email_block(text: str, subject: str | None = None, sender: str | None = None) -> str:
    header = []
    if subject:
        header.append(f"Betreff: {subject}")
    if sender:
        header.append(f"Von: {sender}")
    head = "\n".join(header)
    return f"{head}\n\n{text}".strip() if head else text


def system_message(config: UseCaseConfig) -> str:
    domain = f" im Bereich {config.domain}" if config.domain else ""
    return (
        f"Du verarbeitest eingehende E-Mails{domain} für ein Unternehmen. "
        "Du arbeitest genau, erfindest nichts und antwortest ausschließlich mit JSON nach dem vorgegebenen Schema."
    )


def classification_prompt(config: UseCaseConfig, email: str) -> str:
    lines = []
    for cat in config.categories:
        extra = f" Stichworte: {', '.join(cat.keywords)}." if cat.keywords else ""
        lines.append(f"- {cat.key}: {cat.label}. {cat.description}{extra}".strip())
    hints = f"\nHinweise des Kunden:\n{config.prompt_hints}\n" if config.prompt_hints else ""
    fallback = (
        f"\nWenn keine Kategorie passt, wähle '{config.fallback_category}'." if config.fallback_category else ""
    )
    return (
        "Ordne die E-Mail genau einer Kategorie zu.\n\n"
        "Kategorien:\n" + "\n".join(lines) + "\n"
        f"{hints}{fallback}\n"
        "confidence: high, wenn die Zuordnung eindeutig ist; medium, wenn zwei Kategorien in Frage kommen; "
        "low, wenn die Mail unklar ist.\n\n"
        f"E-Mail:\n---\n{email}\n---"
    )


def _describe(field: FieldDef) -> str:
    parts = [f"- {field.name} ({field.type}{', Pflicht' if field.required else ''})"]
    if field.label:
        parts.append(f": {field.label}")
    if field.description:
        parts.append(f". {field.description}")
    if field.type == "enum":
        parts.append(f". Erlaubt: {', '.join(field.enum_values)}")
    if field.type == "list":
        sub = ", ".join(f"{i.name} ({i.type})" for i in field.item_fields)
        parts.append(f". Liste von Einträgen mit {sub}")
    return "".join(parts)


def extraction_prompt(config: UseCaseConfig, category_key: str, email: str, today: date | None = None) -> str:
    cat = config.category(category_key)
    fields = config.fields_for(category_key)
    language = LANG.get(config.language, config.language)
    hints = f"\nHinweise des Kunden:\n{config.prompt_hints}\n" if config.prompt_hints else ""
    label = f"{cat.label}: {cat.description}" if cat else category_key
    return (
        f"Die E-Mail gehört zur Kategorie {label}\n"
        "Lies die folgenden Felder aus:\n"
        + "\n".join(_describe(f) for f in fields)
        + "\n\nRegeln:\n"
        "- Übernimm nur, was in der Mail steht. Fehlt eine Angabe, setze value auf null. Rate nie.\n"
        "- evidence ist ein wörtliches, kurzes Zitat aus der Mail (höchstens 200 Zeichen), aus dem der Wert "
        "stammt. Ohne Beleg: null.\n"
        "- confidence: high, wenn der Wert ausdrücklich in der Mail steht; medium, wenn er abgeleitet ist; "
        "low, wenn er unsicher ist.\n"
        "- Datumsangaben im Format YYYY-MM-DD. Relative Angaben wie 'gestern' rechnest du vom heutigen Datum "
        f"({(today or date.today()).isoformat()}) aus und setzt confidence auf medium.\n"
        "- Zahlen ohne Einheit und ohne Tausenderpunkt.\n"
        f"- summary ist ein klarer Titel auf {language}, höchstens 120 Zeichen.\n"
        f"{hints}\n"
        f"E-Mail:\n---\n{email}\n---"
    )


__all__ = ["classification_prompt", "email_block", "extraction_prompt", "system_message"]
