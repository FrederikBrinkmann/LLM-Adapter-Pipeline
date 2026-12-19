"""Feld-Mapping: verwandelt das Ergebnis in das JSON, das ein Zielsystem erwartet.

Die Vorlage ist ein beliebiges JSON. Strings werden mit Jinja2 (Sandbox) gerendert.
Steht in einem String nur ein Ausdruck wie "{{ fields.amount }}", bleibt der Typ erhalten
(Zahl, Liste, null). Beispiel:

    {"title": "{{ summary }}", "amount": "{{ fields.claim_amount }}",
     "tags": ["inbound", "{{ category }}"], "customer": {"email": "{{ fields.email | default('') }}"}}
"""
from __future__ import annotations

import re
from typing import Any

from jinja2 import StrictUndefined, TemplateError, Undefined
from jinja2.sandbox import SandboxedEnvironment

_ENV = SandboxedEnvironment(autoescape=False, undefined=Undefined)
_STRICT_ENV = SandboxedEnvironment(autoescape=False, undefined=StrictUndefined)
_SINGLE_EXPR = re.compile(r"^\s*\{\{\s*(.+?)\s*\}\}\s*$", re.DOTALL)


class MappingError(ValueError):
    pass


def _render_string(template: str, context: dict[str, Any], strict: bool) -> Any:
    env = _STRICT_ENV if strict else _ENV
    try:
        single = _SINGLE_EXPR.match(template)
        if single and "{{" not in single.group(1):
            value = env.compile_expression(single.group(1), undefined_to_none=True)(**context)
            return None if isinstance(value, Undefined) else value
        if "{{" not in template and "{%" not in template:
            return template
        return env.from_string(template).render(**context)
    except TemplateError as exc:
        raise MappingError(f"Vorlage '{template[:60]}': {exc}") from exc


def render_mapping(template: Any, context: dict[str, Any], *, strict: bool = False) -> Any:
    if isinstance(template, str):
        return _render_string(template, context, strict)
    if isinstance(template, list):
        return [render_mapping(item, context, strict=strict) for item in template]
    if isinstance(template, dict):
        return {str(key): render_mapping(value, context, strict=strict) for key, value in template.items()}
    return template


def default_payload(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": "inbound-lab",
        "job_id": context["job"]["id"],
        "use_case": context["use_case"]["slug"],
        "category": context["category"],
        "priority": context["priority"],
        "confidence": context["confidence"],
        "summary": context["summary"],
        "fields": context["fields"],
        "missing_fields": context["missing_fields"],
        "email": context["email"],
    }


def build_payload(template: dict[str, Any] | None, context: dict[str, Any]) -> dict[str, Any]:
    if not template:
        return default_payload(context)
    rendered = render_mapping(template, context)
    if not isinstance(rendered, dict):
        raise MappingError("Das Mapping muss ein JSON-Objekt ergeben")
    return rendered


__all__ = ["MappingError", "build_payload", "default_payload", "render_mapping"]
