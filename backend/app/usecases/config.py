"""Das Use-Case-Profil: alles, was sich pro Kunde und Anwendungsfall unterscheidet."""
from __future__ import annotations

import json
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from .mapping import MappingError, check_template

FieldType = Literal["string", "text", "number", "integer", "boolean", "date", "enum", "email", "phone", "list"]
ListItemType = Literal["string", "number", "integer", "boolean", "date", "enum"]
Operator = Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "contains", "exists", "missing"]
Priority = Literal["low", "medium", "high", "urgent"]

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
MAX_FIELDS_PER_CATEGORY = 25

# Grenzen für neue Konfigurationen (siehe check_new_config): halten die Arbeit je Mail und die
# Größe jeder gespeicherten Version klein
MAX_CONFIG_BYTES = 200_000
MAX_CATEGORIES = 20
MAX_ITEM_FIELDS = 15
MAX_ENUM_VALUES = 50
MAX_KEYWORDS = 30
MAX_PRIORITY_RULES = 30
MAX_CONDITIONS = 10
MAX_CONNECTORS_PER_CATEGORY = 10
TEXT_LIMITS = {
    "label": 120, "description": 2_000, "example": 500, "note": 500, "followup_instructions": 4_000,
    "domain": 2_000, "prompt_hints": 4_000, "sender_name": 120, "signature": 2_000, "language": 10,
    "default_model": 100, "fallback_category": 48,
}
MAX_LIST_TEXT = 200  # je Wert in enum_values und keywords
RESERVED_NAMES = {
    "summary", "category", "priority", "confidence",
    # Methodennamen von dict kollidieren im Mapping mit fields.<name>
    "items", "keys", "values", "get", "pop", "update", "copy", "clear", "setdefault", "popitem",
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListItemField(_Strict):
    name: str
    type: ListItemType = "string"
    description: str = ""
    enum_values: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not NAME_PATTERN.match(value):
            raise ValueError("Name: nur Kleinbuchstaben, Ziffern und _, beginnend mit Buchstaben")
        return value


class FieldDef(_Strict):
    name: str
    label: str = ""
    type: FieldType = "string"
    required: bool = False
    description: str = ""
    enum_values: list[str] = Field(default_factory=list)
    item_fields: list[ListItemField] = Field(default_factory=list, description="Unterfelder bei type=list")
    example: Optional[str] = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not NAME_PATTERN.match(value):
            raise ValueError("Name: nur Kleinbuchstaben, Ziffern und _, beginnend mit Buchstaben")
        if value in RESERVED_NAMES:
            raise ValueError(f"'{value}' ist reserviert")
        return value

    @model_validator(mode="after")
    def _check(self) -> "FieldDef":
        if self.type == "enum" and not self.enum_values:
            raise ValueError(f"Feld '{self.name}': enum braucht enum_values")
        if self.type == "list" and not self.item_fields:
            raise ValueError(f"Feld '{self.name}': list braucht item_fields")
        return self


class Condition(_Strict):
    field: str  # Feldname oder category / confidence
    op: Operator = "eq"
    value: Any = None


class PriorityRule(_Strict):
    priority: Priority
    when: list[Condition] = Field(default_factory=list, description="Alle Bedingungen müssen zutreffen")
    note: str = ""


class Category(_Strict):
    key: str
    label: str
    description: str = ""
    keywords: list[str] = Field(default_factory=list)
    fields: list[FieldDef] = Field(default_factory=list)
    priority_rules: list[PriorityRule] = Field(default_factory=list)
    default_priority: Priority = "medium"
    connector_ids: list[int] = Field(default_factory=list)
    mapping: Optional[dict[str, Any]] = Field(default=None, description="JSON-Vorlage für das Zielsystem")
    review_threshold: Optional[float] = Field(default=None, ge=0, le=1)
    auto_deliver: bool = True
    always_review: bool = False
    followup_instructions: str = ""

    @field_validator("key")
    @classmethod
    def _key(cls, value: str) -> str:
        if not NAME_PATTERN.match(value):
            raise ValueError("Schlüssel: nur Kleinbuchstaben, Ziffern und _")
        return value

    @model_validator(mode="after")
    def _check(self) -> "Category":
        names = [f.name for f in self.fields]
        if len(names) != len(set(names)):
            raise ValueError(f"Kategorie '{self.key}': Feldnamen sind doppelt")
        if len(names) > MAX_FIELDS_PER_CATEGORY:
            raise ValueError(f"Kategorie '{self.key}': höchstens {MAX_FIELDS_PER_CATEGORY} Felder")
        return self


class UseCaseConfig(_Strict):
    language: str = "de"
    domain: str = Field(default="", description="Kurze Beschreibung des Geschäfts für den Prompt")
    prompt_hints: str = ""
    default_model: Optional[str] = None
    review_threshold: float = Field(default=0.8, ge=0, le=1)
    common_fields: list[FieldDef] = Field(
        default_factory=list, description="Felder, die in jeder Kategorie ausgelesen werden"
    )
    categories: list[Category] = Field(min_length=1)
    fallback_category: Optional[str] = Field(
        default=None, description="Kategorie, wenn nichts passt; landet immer in der Prüfung"
    )
    priority_rules: list[PriorityRule] = Field(default_factory=list)
    default_mapping: Optional[dict[str, Any]] = None
    sender_name: str = ""
    signature: str = ""
    # Ab dieser Punktzahl (0–1) gilt eine Mail als Anweisungsversuch; leer = LLM_PIPELINE_INJECTION_THRESHOLD
    injection_threshold: Optional[float] = Field(default=None, ge=0.1, le=1)
    # Vier-Augen-Prinzip: Hochrisiko-Vorgänge (Bankverbindung, Zahlung, Löschung) brauchen zwei Freigaben
    # von zwei verschiedenen Personen des Mandanten
    four_eyes: bool = True

    @model_validator(mode="before")
    @classmethod
    def _size(cls, data: Any, info: ValidationInfo) -> Any:
        if info.context and info.context.get("strict"):
            try:
                size = len(json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"))
            except (TypeError, ValueError) as exc:
                raise ValueError("Konfiguration ist kein gültiges JSON") from exc
            if size > MAX_CONFIG_BYTES:
                raise ValueError(f"Konfiguration zu groß (höchstens {MAX_CONFIG_BYTES // 1000} kB)")
        return data

    @model_validator(mode="after")
    def _check(self, info: ValidationInfo) -> "UseCaseConfig":
        keys = [c.key for c in self.categories]
        if len(keys) != len(set(keys)):
            raise ValueError("Kategorie-Schlüssel sind doppelt")
        if self.fallback_category and self.fallback_category not in keys:
            raise ValueError("fallback_category muss eine der Kategorien sein")
        common = {f.name for f in self.common_fields}
        for cat in self.categories:
            clash = common & {f.name for f in cat.fields}
            if clash:
                raise ValueError(f"Kategorie '{cat.key}': {sorted(clash)} sind schon gemeinsame Felder")
            if len(common) + len(cat.fields) > MAX_FIELDS_PER_CATEGORY:
                raise ValueError(f"Kategorie '{cat.key}': höchstens {MAX_FIELDS_PER_CATEGORY} Felder inkl. gemeinsamer")
        if info.context and info.context.get("strict"):
            check_new_config(self)
        return self

    def category(self, key: str | None) -> Category | None:
        return next((c for c in self.categories if c.key == key), None)

    def fields_for(self, key: str) -> list[FieldDef]:
        cat = self.category(key)
        return [*self.common_fields, *(cat.fields if cat else [])]

    def threshold_for(self, key: str) -> float:
        cat = self.category(key)
        if cat and cat.review_threshold is not None:
            return cat.review_threshold
        return self.review_threshold

    def connector_ids(self) -> set[int]:
        return {cid for cat in self.categories for cid in cat.connector_ids}


def check_new_config(config: UseCaseConfig) -> None:
    """Strengere Prüfung für neue oder geänderte Konfigurationen.

    Gespeicherte Versionen werden beim Laden nur auf ihre Struktur geprüft, damit ältere Versionen
    lesbar bleiben, wenn die Regeln strenger werden.
    """
    def most(items: list, limit: int, what: str) -> None:
        if len(items) > limit:
            raise ValueError(f"{what}: höchstens {limit}")

    def texts(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                where = f"{path}.{key}" if path else key
                if key in ("mapping", "default_mapping"):
                    continue  # Vorlagen prüft check_template
                if key in TEXT_LIMITS and isinstance(value, str) and len(value) > TEXT_LIMITS[key]:
                    raise ValueError(f"{where}: höchstens {TEXT_LIMITS[key]} Zeichen")
                if key in ("enum_values", "keywords") and isinstance(value, list):
                    if any(len(str(v)) > MAX_LIST_TEXT for v in value):
                        raise ValueError(f"{where}: höchstens {MAX_LIST_TEXT} Zeichen je Eintrag")
                texts(value, where)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                texts(value, f"{path}[{index}]")

    most(config.categories, MAX_CATEGORIES, "Kategorien")
    most(config.priority_rules, MAX_PRIORITY_RULES, "Prioritätsregeln")
    for rule in config.priority_rules:
        most(rule.when, MAX_CONDITIONS, "Bedingungen je Regel")
    for fdef in config.common_fields:
        most(fdef.enum_values, MAX_ENUM_VALUES, f"Feld '{fdef.name}', Auswahlwerte")
        most(fdef.item_fields, MAX_ITEM_FIELDS, f"Feld '{fdef.name}', Unterfelder")
    for cat in config.categories:
        most(cat.keywords, MAX_KEYWORDS, f"Kategorie '{cat.key}', Stichwörter")
        most(cat.priority_rules, MAX_PRIORITY_RULES, f"Kategorie '{cat.key}', Prioritätsregeln")
        most(cat.connector_ids, MAX_CONNECTORS_PER_CATEGORY, f"Kategorie '{cat.key}', Zielsysteme")
        for rule in cat.priority_rules:
            most(rule.when, MAX_CONDITIONS, f"Kategorie '{cat.key}', Bedingungen je Regel")
        for fdef in cat.fields:
            most(fdef.enum_values, MAX_ENUM_VALUES, f"Feld '{fdef.name}', Auswahlwerte")
            most(fdef.item_fields, MAX_ITEM_FIELDS, f"Feld '{fdef.name}', Unterfelder")
            for item in fdef.item_fields:
                most(item.enum_values, MAX_ENUM_VALUES, f"Feld '{fdef.name}.{item.name}', Auswahlwerte")
    texts(config.model_dump(mode="json"), "")

    templates = [("Standard-Mapping", config.default_mapping)]
    templates += [(f"Kategorie '{c.key}', Mapping", c.mapping) for c in config.categories]
    for label, template in templates:
        if template is None:
            continue
        try:
            check_template(template)
        except MappingError as exc:
            raise ValueError(f"{label}: {exc}") from exc


def validate_config(data: dict[str, Any]) -> UseCaseConfig:
    """Prüft eine neue Konfiguration (Speichern, Prüfen, Probelauf mit ungespeicherter Konfiguration)."""
    return UseCaseConfig.model_validate(data, context={"strict": True})


__all__ = [
    "Category",
    "Condition",
    "FieldDef",
    "ListItemField",
    "PriorityRule",
    "UseCaseConfig",
    "check_new_config",
    "validate_config",
]
