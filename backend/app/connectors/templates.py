"""Vorlagen für verbreitete Zielsysteme (docs/zielsysteme.md).

Eine Vorlage füllt Adresse, Anmeldung, Verbindungstest und den Aufbau der Anfrage vor. Sie baut auf dem
REST- bzw. Webhook-Konnektor auf: gleicher Schutz vor Anfragen ins interne Netz, verschlüsselte Geheimnisse,
dieselben Wiederholungen. Der Aufbau der Anfrage ist fester Code mit einer Liste erlaubter Angaben, kein
frei editierbares Mapping.

Freigaben bleiben immer in Inbound Lab. Keine Vorlage nimmt Antworten, Freigaben oder Befehle aus dem
Zielsystem entgegen; Buchhaltungsvorlagen legen nur Entwürfe an und buchen oder zahlen nie.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Callable, Literal, Optional

from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, field_validator

from ..config import settings
from ..db import ConnectorType
from ..security.risk import RISK_LABELS
from ..security.validation import IBAN_LIKE
from .base import DeliveryError

FieldKind = Literal["text", "url", "email", "bool", "select", "number", "field"]


@dataclass(frozen=True)
class FormField:
    key: str
    label: str
    help: str
    kind: FieldKind = "text"
    default: Any = None
    required: bool = False
    choices: tuple[tuple[Any, str], ...] = ()
    placeholder: str = ""

    def describe(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "help": self.help, "kind": self.kind, "default": self.default,
                "required": self.required, "choices": [{"value": v, "label": label} for v, label in self.choices],
                "placeholder": self.placeholder}


@dataclass(frozen=True)
class SecretField:
    key: str  # einer der Geheimnis-Schlüssel des Konnektor-Typs (http.SECRET_KEYS)
    label: str
    help: str
    required: bool = True
    is_url: bool = False  # Adresse mit Signatur: verschlüsselt speichern, vor dem Speichern prüfen

    def describe(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "help": self.help, "required": self.required,
                "kind": "url" if self.is_url else "password"}


@dataclass(frozen=True)
class Template:
    id: str
    name: str
    group: str
    summary: str
    type: ConnectorType
    values_model: type[BaseModel]
    make_config: Callable[[Any], dict[str, Any]]
    build: Optional[Callable[[dict[str, Any], Any], dict[str, Any]]]  # None: Payload des Use-Cases unverändert
    fields: tuple[FormField, ...]
    secrets: tuple[SecretField, ...]
    auth: str
    check: str
    notes: tuple[str, ...] = ()
    # Hochrisiko-Vorgänge (Bankverbindung, Zahlung, Löschung) nur nach Freigabe durch zwei Personen
    four_eyes: bool = False
    sends: tuple[str, ...] = field(default=())  # was übertragen wird, für die Oberfläche

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "group": self.group, "summary": self.summary,
                "type": self.type.value, "fields": [f.describe() for f in self.fields],
                "secrets": [s.describe() for s in self.secrets], "auth": self.auth, "check": self.check,
                "notes": list(self.notes), "four_eyes": self.four_eyes, "sends": list(self.sends)}


class _Values(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _HttpsBase(_Values):
    """Adresse einer Instanz: nur https."""

    base_url: HttpUrl

    @field_validator("base_url")
    @classmethod
    def _https(cls, value: HttpUrl) -> HttpUrl:
        if value.scheme != "https":
            raise ValueError("Bitte eine https-Adresse angeben")
        return value


def _base(values: Any) -> str:
    return str(values.base_url).rstrip("/")


# Hilfen für den Aufbau ---------------------------------------------------------------------
_IBAN_ANYCASE = re.compile(IBAN_LIKE.pattern, re.I)
_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
IBAN_REMOVED = "[IBAN entfernt]"


def clip(text: Any, limit: int) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def without_iban(text: Any) -> str:
    """Entfernt alles, was wie eine IBAN aussieht (auch ohne gültige Prüfsumme)."""
    return _IBAN_ANYCASE.sub(IBAN_REMOVED, str(text or ""))


def without_contact(text: Any) -> str:
    """Ohne IBAN und ohne E-Mail-Adressen (für Benachrichtigungen an viele Leser)."""
    return _EMAIL.sub("[Adresse entfernt]", without_iban(text))


def risk_labels(ctx: dict[str, Any]) -> list[str]:
    return [RISK_LABELS.get(code, code) for code in ctx.get("risk") or []]


def tag(value: Any) -> str:
    """Schlagwort ohne Leerzeichen und Sonderzeichen (Zammad-Tags, Jira-Labels)."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value or "").strip()).strip("-")[:50]


def _field_lines(ctx: dict[str, Any]) -> list[str]:
    lines = []
    for name, value in (ctx.get("fields") or {}).items():
        if value in (None, "", [], {}):
            continue
        label = (ctx.get("field_labels") or {}).get(name) or name
        lines.append(f"{label}: {clip(value, 500)}")
    return lines


def job_context(session, job) -> dict[str, Any]:
    """Was eine Vorlage über einen Vorgang wissen darf. Den Mailtext enthält der Kontext nicht."""
    from ..services.usecases import load_config

    result = job.result_json or {}
    fields = {name: (res or {}).get("value") for name, res in (result.get("fields") or {}).items()}
    labels: dict[str, str] = {}
    try:
        config = load_config(session, job.use_case_id, job.use_case_version)
        labels = {f.name: f.label or f.name for f in config.fields_for(job.category or "")}
    except Exception:  # noqa: BLE001 - Bezeichnungen sind nur Komfort
        labels = {}
    security = job.security or {}
    approvers = {a.get("user_id") for a in security.get("approvals") or [] if a.get("user_id") is not None}
    return {
        "job_id": job.id,
        "link": f"{settings.public_base}/inbox/{job.id}",
        "subject": job.subject or "",
        "sender_email": job.sender_email or "",
        "sender_name": job.sender_name or "",
        "category": job.category or "",
        "category_label": result.get("category_label") or job.category or "",
        "priority": job.priority or "medium",
        "summary": result.get("summary") or "",
        "fields": fields,
        "field_labels": labels,
        "risk": list((security.get("policy") or {}).get("risk") or []),
        "approvals": len(approvers),
        "payload": job.payload_json or {},
    }


def job_meta(ctx: dict[str, Any]) -> dict[str, Any]:
    """Angaben zum Vorgang ohne Inhalte für Webhooks."""
    return {"id": ctx["job_id"], "url": ctx["link"], "category": ctx["category"], "priority": ctx["priority"]}


def job_meta_of(job) -> dict[str, Any]:
    return {"id": job.id, "url": f"{settings.public_base}/inbox/{job.id}", "category": job.category or "",
            "priority": job.priority or "medium"}


def sample_context() -> dict[str, Any]:
    """Testvorgang für Verbindungstests: erfundene Werte, keine echten Daten."""
    return {
        "job_id": 0,
        "link": f"{settings.public_base}/inbox",
        "subject": "Testvorgang von Inbound Lab",
        "sender_email": "test@example.org",
        "sender_name": "Inbound Lab",
        "category": "test",
        "category_label": "Test",
        "priority": "low",
        "summary": "Testvorgang von Inbound Lab. Kann gelöscht werden.",
        "fields": {},
        "field_labels": {},
        "risk": [],
        "approvals": 0,
        "payload": {"test": True, "summary": "Testvorgang von Inbound Lab", "fields": {}},
        "test": True,
    }


# Zammad ------------------------------------------------------------------------------------
class ZammadValues(_HttpsBase):
    group: str = Field(default="Users", min_length=1, max_length=160)
    internal: bool = True
    fallback_customer: str = Field(default="", max_length=200)
    extra_tags: str = Field(default="", max_length=300)


ZAMMAD_PRIORITY = {"low": "1 low", "medium": "2 normal", "high": "3 high", "urgent": "3 high"}


def _zammad_config(v: ZammadValues) -> dict[str, Any]:
    base = _base(v)
    return {"url": f"{base}/api/v1/tickets", "method": "POST", "check_url": f"{base}/api/v1/users/me",
            "auth": {"type": "api_key", "header_name": "Authorization", "prefix": "Token token="},
            "success_codes": [200, 201], "reference_path": "number", "send_idempotency_key": False}


def _zammad_build(ctx: dict[str, Any], v: ZammadValues) -> dict[str, Any]:
    customer = ctx.get("sender_email") or v.fallback_customer
    if not customer:
        raise DeliveryError("Zammad braucht einen Kunden: Absender fehlt und keine Ersatz-Adresse eingestellt",
                            retryable=False)
    title = clip(ctx.get("subject") or ctx.get("summary") or f"Vorgang {ctx['job_id']}", 200)
    body = "\n".join([ctx.get("summary") or "", "", *_field_lines(ctx), "", f"Vorgang in Inbound Lab: {ctx['link']}"])
    tags = [tag(ctx.get("category")), tag(f"prio-{ctx.get('priority')}"),
            *(tag(t) for t in v.extra_tags.split(","))]
    return {
        "title": title,
        "group": v.group,
        "customer_id": f"guess:{customer}",
        "priority": ZAMMAD_PRIORITY.get(ctx.get("priority") or "", "2 normal"),
        "article": {"subject": title, "body": body.strip(), "type": "note", "internal": v.internal,
                    "content_type": "text/plain"},
        "tags": ",".join(dict.fromkeys(t for t in tags if t)),
    }


ZAMMAD = Template(
    id="zammad",
    name="Zammad",
    group="Ticketsystem",
    summary="Legt je Vorgang ein Ticket mit Notiz an. Tags aus Kategorie und Priorität.",
    type=ConnectorType.REST,
    values_model=ZammadValues,
    make_config=_zammad_config,
    build=_zammad_build,
    fields=(
        FormField("base_url", "Adresse der Zammad-Instanz", "Ohne Pfad, z. B. https://support.firma.de", "url",
                  required=True, placeholder="https://support.firma.de"),
        FormField("group", "Gruppe", "Zammad-Gruppe, in der die Tickets landen (muss es geben).", default="Users",
                  required=True),
        FormField("internal", "Notiz nur intern", "Der Artikel ist dann für Kundinnen und Kunden nicht sichtbar.",
                  "bool", default=True),
        FormField("fallback_customer", "Ersatz-Kunde", "E-Mail-Adresse, wenn der Vorgang keinen Absender hat. "
                  "Sonst ist der Absender der Kunde (Zammad legt ihn bei Bedarf an).", "email"),
        FormField("extra_tags", "Weitere Tags", "Kommagetrennt, zusätzlich zu Kategorie und Priorität."),
    ),
    secrets=(SecretField("api_key", "Zugriffstoken",
                         "Unter Profil > Token-Zugriff anlegen, Berechtigung ticket.agent."),),
    auth="Header Authorization: Token token=…",
    check="GET /api/v1/users/me",
    sends=("Betreff als Titel", "Zusammenfassung und ausgelesene Felder als Notiz", "Absender als Kunde",
           "Kategorie und Priorität als Tags", "Link zum Vorgang"),
)


# Microsoft Teams (Workflows) ---------------------------------------------------------------
# Nur diese Angaben dürfen in die Karte: keine IBAN, kein Mailtext, keine Felder, kein Absender.
TEAMS_ALLOWED = ("job_id", "link", "subject", "category_label", "priority", "risk")
PRIORITY_DE = {"low": "niedrig", "medium": "normal", "high": "hoch", "urgent": "dringend"}


class TeamsValues(_Values):
    show_subject: bool = True
    heading: str = Field(default="Neuer Vorgang in Inbound Lab", min_length=2, max_length=80)


def _teams_config(v: TeamsValues) -> dict[str, Any]:
    return {"url_secret": True, "method": "POST", "auth": {"type": "none"}, "success_codes": [200, 201, 202],
            "send_idempotency_key": False}


def _teams_card(safe: dict[str, Any], v: TeamsValues) -> dict[str, Any]:
    subject = clip(without_contact(safe["subject"]), 150) if v.show_subject and safe["subject"] else ""
    body: list[dict[str, Any]] = [
        {"type": "TextBlock", "text": clip(v.heading, 80), "weight": "Bolder", "size": "Medium", "wrap": True},
    ]
    if subject:
        body.append({"type": "TextBlock", "text": subject, "wrap": True})
    body.append({"type": "FactSet", "facts": [
        {"title": "Vorgang", "value": f"#{safe['job_id']}"},
        {"title": "Kategorie", "value": clip(without_contact(safe["category_label"]), 80) or "–"},
        {"title": "Priorität", "value": PRIORITY_DE.get(safe["priority"], clip(safe["priority"], 20))},
    ]})
    labels = [RISK_LABELS.get(code, "Hochrisiko") for code in safe["risk"] or []]
    if labels:
        body.append({"type": "TextBlock", "color": "Attention", "wrap": True, "weight": "Bolder",
                     "text": "Achtung: " + "; ".join(dict.fromkeys(labels)) + ". Freigabe nur in Inbound Lab."})
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
            "version": "1.4", "body": body,
            # Nur ein Link zurück: Freigaben und Antworten gibt es in Teams nicht
            "actions": [{"type": "Action.OpenUrl", "title": "In Inbound Lab öffnen", "url": safe["link"]}]}
    return {"type": "message", "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]}


def _teams_build(ctx: dict[str, Any], v: TeamsValues) -> dict[str, Any]:
    return _teams_card({key: ctx.get(key) for key in TEAMS_ALLOWED}, v)


TEAMS = Template(
    id="teams",
    name="Microsoft Teams",
    group="Benachrichtigung",
    summary="Meldet neue Vorgänge als Karte in einem Kanal. Nur Hinweis mit Link, keine Inhalte, keine Freigabe.",
    type=ConnectorType.REST,
    values_model=TeamsValues,
    make_config=_teams_config,
    build=_teams_build,
    fields=(
        FormField("heading", "Überschrift", "Erste Zeile der Karte.", default="Neuer Vorgang in Inbound Lab",
                  required=True),
        FormField("show_subject", "Betreff zeigen", "Betreff der Mail in der Karte (E-Mail-Adressen und IBAN "
                  "werden entfernt). Aus: nur Vorgangsnummer.", "bool", default=True),
    ),
    secrets=(SecretField("url", "Workflow-Adresse",
                         "In Teams: Workflows > „Post to a channel when a webhook request is received“, die "
                         "angezeigte Adresse kopieren. Sie enthält eine Signatur und wird verschlüsselt gespeichert.",
                         is_url=True),),
    auth="Signatur in der Workflow-Adresse",
    check="Sendet eine Testkarte in den Kanal",
    notes=("Nur Benachrichtigung: Freigaben bleiben in Inbound Lab.",
           "Keine IBAN, kein Mailtext, keine ausgelesenen Felder, kein Absender."),
    sends=("Vorgangsnummer und Link", "Betreff (ohne Adressen und IBAN)", "Kategorie", "Priorität",
           "Risikohinweis"),
)


# n8n und Make: signierter Webhook ----------------------------------------------------------
class AutomationValues(_Values):
    url: HttpUrl
    event: str = Field(default="case.created", pattern=r"^[a-z][a-z0-9_.-]{1,60}$")

    @field_validator("url")
    @classmethod
    def _https(cls, value: HttpUrl) -> HttpUrl:
        if value.scheme != "https":
            raise ValueError("Bitte eine https-Adresse angeben")
        return value


def _automation_config(v: AutomationValues) -> dict[str, Any]:
    return {"url": str(v.url), "event": v.event}


_SIGNING = SecretField("signing_secret", "Signing-Secret",
                       "Langer Zufallswert, z. B. 32 Zeichen. Derselbe Wert gehört in die Prüfung im Workflow "
                       "(siehe Anleitung).")
_AUTOMATION_SENDS = ("Umschlag mit schema_version, id, event, created_at", "Vorgangsnummer, Link, Kategorie, Priorität",
                     "Payload aus dem Mapping des Use-Cases")


def _automation(template_id: str, name: str, url_help: str, placeholder: str) -> Template:
    return Template(
        id=template_id,
        name=name,
        group="Automatisierung",
        summary="Signierter Webhook mit versioniertem Payload. Ihr Workflow prüft die Signatur und arbeitet weiter.",
        type=ConnectorType.WEBHOOK,
        values_model=AutomationValues,
        make_config=_automation_config,
        build=None,
        fields=(
            FormField("url", "Webhook-Adresse", url_help, "url", required=True, placeholder=placeholder),
            FormField("event", "Event", "Steht im Feld event, damit ein Workflow mehrere Arten unterscheiden kann.",
                      default="case.created", required=True),
        ),
        secrets=(_SIGNING,),
        auth="HMAC-SHA256 in X-Inbound-Signature",
        check="Sendet einen signierten Testvorgang",
        notes=("Ihr Workflow muss die Signatur prüfen, bevor er etwas tut.",
               "Freigaben bleiben in Inbound Lab: Antworten des Workflows werden nicht ausgewertet."),
        sends=_AUTOMATION_SENDS,
    )


N8N = _automation("n8n", "n8n", "Production-URL des Webhook-Knotens (nicht die Test-URL).",
                  "https://n8n.firma.de/webhook/…")
MAKE = _automation("make", "Make", "Adresse des Moduls „Custom webhook“.", "https://hook.eu1.make.com/…")


# Buchhaltung: Lexware Office und sevDesk ---------------------------------------------------
# Nur Belegentwürfe: nie buchen, nie zahlen, keine Kontakte anlegen, keine IBAN übertragen.
BERLIN = ZoneInfo("Europe/Berlin")
_DATE_DE = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*$")


def parse_date(value: Any) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    match = _DATE_DE.match(text)
    try:
        if match:
            return date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def parse_amount(value: Any) -> Decimal | None:
    """1317.2, "1.317,20 EUR", "1,317.20" → Decimal mit zwei Nachkommastellen."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float, Decimal)):
        number = Decimal(str(value))
    else:
        text = re.sub(r"[^\d,.-]", "", str(value))
        if "," in text and "." in text:
            text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
        elif "," in text:
            text = text.replace(".", "").replace(",", ".")
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
    if not number.is_finite() or number <= 0:
        return None
    return number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _scrub(value: Any) -> Any:
    """Entfernt IBAN-artige Zeichenfolgen aus allen Texten eines Belegs."""
    if isinstance(value, str):
        return without_iban(value)
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


class VoucherValues(_HttpsBase):
    field_supplier: str = Field(default="lieferant", min_length=1, max_length=64)
    field_number: str = Field(default="rechnungsnummer", min_length=1, max_length=64)
    field_amount: str = Field(default="betrag", min_length=1, max_length=64)
    field_date: str = Field(default="rechnungsdatum", min_length=1, max_length=64)
    field_due: str = Field(default="faellig_am", max_length=64)
    tax_rate: Literal[0, 7, 19] = 19


class LexwareValues(VoucherValues):
    base_url: HttpUrl = HttpUrl("https://api.lexware.io")
    category_id: str = Field(default="", max_length=64)


class SevdeskValues(VoucherValues):
    base_url: HttpUrl = HttpUrl("https://my.sevdesk.de")
    account_datev_id: str = Field(default="", max_length=32, pattern=r"^\d*$")
    tax_rule_id: str = Field(default="", max_length=32, pattern=r"^\d*$")


@dataclass
class _Voucher:
    supplier: str
    number: str
    gross: Decimal
    tax: Decimal
    voucher_date: date
    due: date | None
    remark: str


def _voucher(ctx: dict[str, Any], v: VoucherValues, system: str) -> _Voucher:
    fields = ctx.get("fields") or {}
    gross = parse_amount(fields.get(v.field_amount))
    if gross is None:
        raise DeliveryError(f"{system}: Betrag fehlt oder ist ungültig (Feld {v.field_amount})", retryable=False)
    rate = Decimal(v.tax_rate)
    tax = (gross - gross / (1 + rate / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    voucher_date = parse_date(fields.get(v.field_date))
    remark = f"Belegentwurf aus Inbound Lab, Vorgang #{ctx['job_id']}: {ctx['link']}"
    if voucher_date is None:
        voucher_date = datetime.now(BERLIN).date()
        remark += " Belegdatum fehlte, bitte prüfen."
    return _Voucher(supplier=clip(without_iban(fields.get(v.field_supplier)), 120),
                    number=clip(without_iban(fields.get(v.field_number)), 60), gross=gross, tax=tax,
                    voucher_date=voucher_date, due=parse_date(fields.get(v.field_due)) if v.field_due else None,
                    remark=remark)


def _lexware_time(day: date) -> str:
    return datetime(day.year, day.month, day.day, tzinfo=BERLIN).isoformat(timespec="milliseconds")


def _lexware_config(v: LexwareValues) -> dict[str, Any]:
    base = _base(v)
    return {"url": f"{base}/v1/vouchers", "method": "POST", "check_url": f"{base}/v1/profile",
            "auth": {"type": "bearer"}, "success_codes": [200, 201], "reference_path": "id",
            "send_idempotency_key": False}


def _lexware_build(ctx: dict[str, Any], v: LexwareValues) -> dict[str, Any]:
    voucher = _voucher(ctx, v, "Lexware Office")
    item: dict[str, Any] = {"amount": float(voucher.gross), "taxAmount": float(voucher.tax),
                            "taxRatePercent": v.tax_rate}
    if v.category_id:
        item["categoryId"] = v.category_id
    body = {
        "type": "purchaseinvoice",
        "voucherStatus": "unchecked",  # „zu prüfen“: nicht gebucht, keine Zahlung
        "voucherNumber": voucher.number or f"ILAB-{ctx['job_id']}",
        "voucherDate": _lexware_time(voucher.voucher_date),
        "totalGrossAmount": float(voucher.gross),
        "totalTaxAmount": float(voucher.tax),
        "taxType": "gross",
        "useCollectiveContact": True,  # kein Kontakt, keine Stammdaten
        "remark": clip(f"{voucher.supplier}. {voucher.remark}" if voucher.supplier else voucher.remark, 1000),
        "voucherItems": [item],
    }
    if voucher.due:
        body["dueDate"] = _lexware_time(voucher.due)
    return _scrub(body)


def _sevdesk_config(v: SevdeskValues) -> dict[str, Any]:
    base = _base(v)
    return {"url": f"{base}/api/v1/Voucher/Factory/saveVoucher", "method": "POST",
            "check_url": f"{base}/api/v1/Tools/bookkeepingSystemVersion",
            "auth": {"type": "api_key", "header_name": "Authorization"}, "success_codes": [200, 201],
            "reference_path": "objects.voucher.id", "send_idempotency_key": False}


SEVDESK_DRAFT = 50  # Status „Entwurf“; 100 wäre offen, 1000 bezahlt


def _sevdesk_build(ctx: dict[str, Any], v: SevdeskValues) -> dict[str, Any]:
    voucher = _voucher(ctx, v, "sevDesk")
    head: dict[str, Any] = {
        "objectName": "Voucher", "mapAll": True, "status": SEVDESK_DRAFT, "creditDebit": "C", "voucherType": "VOU",
        "voucherDate": voucher.voucher_date.isoformat(), "supplierName": voucher.supplier or "Unbekannt",
        "description": voucher.number or f"ILAB-{ctx['job_id']}",
    }
    if voucher.due:
        head["paymentDeadline"] = voucher.due.isoformat()
    if v.tax_rule_id:
        head["taxRule"] = {"id": v.tax_rule_id, "objectName": "TaxRule"}
    else:
        head["taxType"] = "default"
    position: dict[str, Any] = {"objectName": "VoucherPos", "mapAll": True, "taxRate": v.tax_rate, "net": False,
                                "sumGross": float(voucher.gross), "comment": clip(voucher.remark, 250)}
    if v.account_datev_id:
        position["accountDatev"] = {"id": v.account_datev_id, "objectName": "AccountDatev"}
    return _scrub({"voucher": head, "voucherPosSave": [position], "voucherPosDelete": None})


_VOUCHER_FIELDS = (
    FormField("field_supplier", "Feld Lieferant", "Name des Felds im Use-Case. Wird nur als Text übernommen, "
              "es entsteht kein Kontakt.", "field", default="lieferant", required=True),
    FormField("field_number", "Feld Rechnungsnummer", "Name des Felds im Use-Case.", "field",
              default="rechnungsnummer", required=True),
    FormField("field_amount", "Feld Bruttobetrag", "Name des Felds im Use-Case. Ohne gültigen Betrag wird "
              "nichts übergeben.", "field", default="betrag", required=True),
    FormField("field_date", "Feld Rechnungsdatum", "Fehlt es, gilt das heutige Datum mit einem Hinweis im Beleg.",
              "field", default="rechnungsdatum", required=True),
    FormField("field_due", "Feld Fälligkeit", "Optional.", "field", default="faellig_am"),
    FormField("tax_rate", "Steuersatz", "Für den ganzen Beleg; Aufteilung bitte im Buchhaltungssystem.", "select",
              default=19, required=True, choices=((19, "19 %"), (7, "7 %"), (0, "0 %"))),
)
_VOUCHER_NOTES = (
    "Nur Belegentwurf: nichts wird gebucht oder bezahlt.",
    "Die IBAN wird nie übertragen und nie in Stammdaten geschrieben; es entsteht kein Kontakt.",
    "Bankverbindung, Zahlung oder anderes Hochrisiko: Übergabe erst nach Freigabe durch zwei Personen.",
)
_VOUCHER_SENDS = ("Lieferant als Text", "Rechnungsnummer", "Rechnungs- und Fälligkeitsdatum", "Bruttobetrag und Steuer",
                  "Link zum Vorgang")

LEXWARE = Template(
    id="lexware",
    name="Lexware Office",
    group="Buchhaltung",
    summary="Legt Eingangsrechnungen als Beleg „zu prüfen“ an. Kein Buchen, keine Zahlung.",
    type=ConnectorType.REST,
    values_model=LexwareValues,
    make_config=_lexware_config,
    build=_lexware_build,
    fields=(
        FormField("base_url", "API-Adresse", "Public API von Lexware Office.", "url", default="https://api.lexware.io",
                  required=True),
        *_VOUCHER_FIELDS,
        FormField("category_id", "Buchungskategorie (ID)", "Optional. Ohne Kategorie ordnen Sie den Beleg in Lexware "
                  "Office zu.", default=""),
    ),
    secrets=(SecretField("token", "API-Schlüssel", "In Lexware Office unter Erweiterungen > Public API erzeugen."),),
    auth="Header Authorization: Bearer …",
    check="GET /v1/profile",
    notes=_VOUCHER_NOTES,
    four_eyes=True,
    sends=_VOUCHER_SENDS,
)

SEVDESK = Template(
    id="sevdesk",
    name="sevDesk",
    group="Buchhaltung",
    summary="Legt Eingangsrechnungen als Beleg im Status Entwurf an. Kein Buchen, keine Zahlung.",
    type=ConnectorType.REST,
    values_model=SevdeskValues,
    make_config=_sevdesk_config,
    build=_sevdesk_build,
    fields=(
        FormField("base_url", "API-Adresse", "Adresse der sevDesk-API.", "url", default="https://my.sevdesk.de",
                  required=True),
        *_VOUCHER_FIELDS,
        FormField("account_datev_id", "Buchungskonto (ID)", "Optional, je nach sevDesk-Version nötig "
                  "(accountDatev).", default=""),
        FormField("tax_rule_id", "Steuerregel (ID)", "Optional; leer bedeutet Standard-Besteuerung.", default=""),
    ),
    secrets=(SecretField("api_key", "API-Token", "In sevDesk unter Einstellungen > Benutzer > API-Token."),),
    auth="Header Authorization: <API-Token>",
    check="GET /api/v1/Tools/bookkeepingSystemVersion",
    notes=_VOUCHER_NOTES,
    four_eyes=True,
    sends=_VOUCHER_SENDS,
)


# Jira Cloud --------------------------------------------------------------------------------
class JiraValues(_HttpsBase):
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    project_key: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,9}$")
    issue_type: str = Field(default="Task", min_length=1, max_length=60)
    extra_labels: str = Field(default="inbound-lab", max_length=300)
    set_priority: bool = False


JIRA_PRIORITY = {"low": "Low", "medium": "Medium", "high": "High", "urgent": "Highest"}


def _jira_config(v: JiraValues) -> dict[str, Any]:
    base = _base(v)
    return {"url": f"{base}/rest/api/3/issue", "method": "POST", "check_url": f"{base}/rest/api/3/myself",
            "auth": {"type": "basic", "username": v.email}, "success_codes": [200, 201], "reference_path": "key",
            "send_idempotency_key": False}


def _adf_text(text: str, href: str | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {"type": "text", "text": text}
    if href:
        node["marks"] = [{"type": "link", "attrs": {"href": href}}]
    return node


def _adf_paragraph(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"type": "paragraph", "content": list(nodes)}


def adf_description(ctx: dict[str, Any]) -> dict[str, Any]:
    """Beschreibung im Atlassian Document Format: Zusammenfassung, Felder als Liste, Link zum Vorgang."""
    content: list[dict[str, Any]] = []
    if ctx.get("summary"):
        content.append(_adf_paragraph(_adf_text(clip(ctx["summary"], 2000))))
    lines = _field_lines(ctx)
    if lines:
        content.append({"type": "bulletList", "content": [
            {"type": "listItem", "content": [_adf_paragraph(_adf_text(line))]} for line in lines]})
    content.append(_adf_paragraph(_adf_text("Vorgang in Inbound Lab: "), _adf_text(f"#{ctx['job_id']}", ctx["link"])))
    return {"type": "doc", "version": 1, "content": content}


def _jira_build(ctx: dict[str, Any], v: JiraValues) -> dict[str, Any]:
    labels = [tag(ctx.get("category")), tag(f"prio-{ctx.get('priority')}"), *(tag(x) for x in v.extra_labels.split(","))]
    fields: dict[str, Any] = {
        "project": {"key": v.project_key},
        "issuetype": {"name": v.issue_type},
        "summary": clip(ctx.get("subject") or ctx.get("summary") or f"Vorgang {ctx['job_id']}", 250),
        "description": adf_description(ctx),
        "labels": list(dict.fromkeys(label for label in labels if label)),
    }
    if v.set_priority:
        fields["priority"] = {"name": JIRA_PRIORITY.get(ctx.get("priority") or "", "Medium")}
    return {"fields": fields}


JIRA = Template(
    id="jira",
    name="Jira Cloud",
    group="Projektmanagement",
    summary="Legt je Vorgang ein Issue an. Beschreibung im Atlassian-Format, Labels aus Kategorie und Priorität.",
    type=ConnectorType.REST,
    values_model=JiraValues,
    make_config=_jira_config,
    build=_jira_build,
    fields=(
        FormField("base_url", "Jira-Adresse", "Ihre Cloud-Instanz ohne Pfad.", "url", required=True,
                  placeholder="https://firma.atlassian.net"),
        FormField("email", "E-Mail des Jira-Kontos", "Zu diesem Konto gehört das API-Token. Am besten ein eigenes "
                  "Konto nur für Inbound Lab mit Rechten im Projekt.", "email", required=True),
        FormField("project_key", "Projektschlüssel", "Großbuchstaben, z. B. SUP.", required=True, placeholder="SUP"),
        FormField("issue_type", "Vorgangstyp", "Name wie in Jira, z. B. Task, Bug oder Aufgabe.", default="Task",
                  required=True),
        FormField("extra_labels", "Weitere Labels", "Kommagetrennt, zusätzlich zu Kategorie und Priorität.",
                  default="inbound-lab"),
        FormField("set_priority", "Priorität setzen", "Nur einschalten, wenn das Feld Priorität im Projekt beim "
                  "Anlegen erlaubt ist.", "bool", default=False),
    ),
    secrets=(SecretField("password", "API-Token", "Unter id.atlassian.com > Sicherheit > API-Token erstellen."),),
    auth="Basic mit E-Mail und API-Token",
    check="GET /rest/api/3/myself",
    sends=("Betreff als Zusammenfassung", "Zusammenfassung und Felder als Beschreibung", "Labels",
           "Link zum Vorgang"),
)


CATALOG: dict[str, Template] = {t.id: t for t in (ZAMMAD, TEAMS, N8N, MAKE, LEXWARE, SEVDESK, JIRA)}


# Zugriff -----------------------------------------------------------------------------------
class TemplateError(ValueError):
    pass


def get_template(template_id: str) -> Template:
    template = CATALOG.get(template_id)
    if template is None:
        raise TemplateError(f"Unbekannte Vorlage: {template_id}")
    return template


def validate_values(template: Template, values: dict[str, Any]) -> BaseModel:
    return template.values_model.model_validate(values)


def _dump(values: BaseModel) -> dict[str, Any]:
    """Angaben zum Speichern; Basisadressen ohne Schrägstrich am Ende, wie eingegeben."""
    data = values.model_dump(mode="json")
    if isinstance(data.get("base_url"), str):
        data["base_url"] = data["base_url"].rstrip("/")
    return data


def validate_template_ref(ctype: ConnectorType, ref: dict[str, Any]) -> dict[str, Any]:
    """Konfiguration mit Vorlage: Vorlage muss zum Typ passen, Angaben müssen gültig sein."""
    template = get_template(str(ref.get("id")))
    if template.type != ctype:
        raise TemplateError(f"Vorlage {template.id} gehört zum Typ {template.type.value}")
    values = validate_values(template, ref.get("values") or {})
    return {"id": template.id, "values": _dump(values)}


def config_from_template(template: Template, values: dict[str, Any]) -> dict[str, Any]:
    parsed = validate_values(template, values)
    return {**template.make_config(parsed), "template": {"id": template.id, "values": _dump(parsed)}}


def template_of(connector) -> Template | None:
    ref = (connector.config or {}).get("template") if connector is not None else None
    if not ref:
        return None
    return CATALOG.get(str(ref.get("id")))


def needs_four_eyes(connector, ctx: dict[str, Any]) -> bool:
    template = template_of(connector)
    return bool(template and template.four_eyes and ctx.get("risk"))


def request_for(connector, ctx: dict[str, Any]) -> dict[str, Any]:
    """Anfrage an das Zielsystem für einen Vorgang. Ohne Vorlage: das Payload des Use-Cases."""
    template = template_of(connector)
    if template is None or template.build is None:
        return ctx["payload"]
    if needs_four_eyes(connector, ctx) and ctx.get("approvals", 0) < 2:
        raise DeliveryError(f"{template.name}: Hochrisiko-Vorgang ohne Freigabe durch zwei Personen, nicht übergeben",
                            retryable=False)
    try:
        values = validate_values(template, (connector.config.get("template") or {}).get("values") or {})
    except ValidationError as exc:
        raise DeliveryError(f"{template.name}: Vorlage ist unvollständig eingerichtet", retryable=False) from exc
    return template.build(ctx, values)


__all__ = [
    "CATALOG",
    "Template",
    "TemplateError",
    "config_from_template",
    "get_template",
    "job_context",
    "job_meta",
    "job_meta_of",
    "needs_four_eyes",
    "request_for",
    "sample_context",
    "template_of",
    "validate_template_ref",
]
