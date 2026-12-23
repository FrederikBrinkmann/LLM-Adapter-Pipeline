"""Feld-Mapping: verwandelt das Ergebnis in das JSON, das ein Zielsystem erwartet.

Die Vorlage ist ein beliebiges JSON. Strings werden mit Jinja2 (Sandbox) gerendert.
Steht in einem String nur ein Ausdruck wie "{{ fields.amount }}", bleibt der Typ erhalten
(Zahl, Liste, null). Beispiel:

    {"title": "{{ summary }}", "amount": "{{ fields.claim_amount }}",
     "tags": ["inbound", "{{ category }}"], "customer": {"email": "{{ fields.email | default('') }}"}}

Die Vorlagen schreibt der Kunde, also gelten sie als nicht vertrauenswürdig. Drei Schichten:

1. Erlaubt sind nur Ausdrücke in ``{{ … }}``: keine ``{% … %}``-Anweisungen (also keine Schleifen),
   keine ``{# … #}``-Kommentare, keine globalen Funktionen (range, lipsum, …), nur eine feste Liste
   von Filtern und von Methoden auf Text, Listen und Objekten. Das prüft schon das Speichern.
2. Rechenoperationen sind begrenzt: ganze Zahlen höchstens 2**64, Exponenten höchstens 64, Texte und
   Listen aus ``*``, ``+``, ``join`` und ``replace`` höchstens 64 kB, ``%`` nur für Zahlen. Das
   gerenderte Ergebnis darf höchstens 256 kB groß sein.
Das Ergebnis ist immer JSON. Werte aus Mail und Modell landen nur als JSON-Werte im Ergebnis und werden
beim Senden JSON-kodiert, nie als Text in JSON hineinkopiert; deshalb ``autoescape=False`` (HTML-Escaping
würde die Werte verfälschen). Texte des Modells sind vorher gekürzt (analyze.mapping_context). Andere
Formate (Formular, XML) gibt es nicht; kämen sie dazu, braucht jedes sein eigenes Escaping.

3. Gerendert wird in einem eigenen, kleinen Prozess ohne Zugangsdaten, mit Speicher- und CPU-Grenze
   und hartem Zeitlimit (siehe render_worker.py). Was die ersten beiden Schichten nicht abfangen,
   kann so höchstens diesen Prozess beenden, nie die API oder den Worker.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from jinja2 import Undefined, nodes
from jinja2 import filters as jinja_filters
from jinja2.exceptions import SecurityError, TemplateError
from jinja2.sandbox import ImmutableSandboxedEnvironment
from jinja2.utils import pass_eval_context

MAX_INT = 2**64
MAX_EXPONENT = 64
MAX_SEQUENCE = 64_000  # Zeichen bzw. Einträge aus einer Rechenoperation
MAX_ITEMS = 10_000  # Einträge, die join verarbeitet
MAX_TEMPLATE_STRING = 8_000  # Zeichen je Vorlagen-String
MAX_PAYLOAD_BYTES = 256_000  # gerendertes Ergebnis als JSON

_SINGLE_EXPR = re.compile(r"^\s*\{\{\s*(.+?)\s*\}\}\s*$", re.DOTALL)

SAFE_FILTERS = (
    "abs", "attr", "capitalize", "count", "d", "default", "dictsort", "e", "escape", "first", "float",
    "int", "items", "last", "length", "list", "lower", "map", "max", "min", "reject", "rejectattr",
    "reverse", "round", "select", "selectattr", "sort", "string", "sum", "title", "tojson", "trim",
    "truncate", "unique", "upper", "urlencode", "wordcount",
)
SAFE_METHODS: dict[type, frozenset[str]] = {
    str: frozenset({
        "capitalize", "casefold", "count", "endswith", "find", "index", "isalnum", "isalpha", "isdigit",
        "islower", "isnumeric", "isspace", "isupper", "lower", "lstrip", "partition", "removeprefix",
        "removesuffix", "rfind", "rindex", "rpartition", "rsplit", "rstrip", "split", "splitlines",
        "startswith", "strip", "swapcase", "title", "upper",
    }),
    dict: frozenset({"get", "items", "keys", "values"}),
    list: frozenset({"count", "index"}),
    tuple: frozenset({"count", "index"}),
}


class MappingError(ValueError):
    pass


def _too_large(what: str = "Ergebnis") -> MappingError:
    return MappingError(f"{what} zu groß (Grenzen: Zahlen bis 2**64, Texte und Listen bis {MAX_SEQUENCE // 1000} kB)")


def _check_int(value: Any) -> None:
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > MAX_INT:
        raise _too_large("Zahl")


def _sized(value: Any) -> bool:
    return isinstance(value, (str, list, tuple))


def _check_binop(operator: str, left: Any, right: Any) -> None:
    _check_int(left)
    _check_int(right)
    if operator == "**":
        if isinstance(right, (int, float)) and not isinstance(right, bool) and abs(right) > MAX_EXPONENT:
            raise MappingError(f"Exponent zu groß (höchstens {MAX_EXPONENT})")
    elif operator == "*":
        for seq, times in ((left, right), (right, left)):
            if _sized(seq) and isinstance(times, int) and len(seq) * max(times, 0) > MAX_SEQUENCE:
                raise _too_large()
    elif operator == "+":
        if _sized(left) and _sized(right) and len(left) + len(right) > MAX_SEQUENCE:
            raise _too_large()
    elif operator == "%" and isinstance(left, str):
        raise MappingError("Formatieren mit % ist nicht erlaubt")


@pass_eval_context
def _join(eval_ctx, value: Any, d: str = "", attribute: Any = None) -> str:
    items = []
    for item in value:
        items.append(item)
        if len(items) > MAX_ITEMS:
            raise _too_large("Liste")
    estimate = len(str(d)) * max(len(items) - 1, 0) + sum(len(str(item)) for item in items)
    if estimate > MAX_SEQUENCE:
        raise _too_large()
    return jinja_filters.do_join(eval_ctx, items, d, attribute)


@pass_eval_context
def _replace(eval_ctx, s: Any, old: Any, new: Any, count: int | None = None) -> str:
    text, old_s, new_s = str(s), str(old), str(new)
    hits = text.count(old_s) if old_s else len(text) + 1
    if count is not None and count >= 0:
        hits = min(hits, count)
    if len(text) + hits * max(len(new_s) - len(old_s), 0) > MAX_SEQUENCE:
        raise _too_large()
    return jinja_filters.do_replace(eval_ctx, s, old, new, count)


class MappingEnvironment(ImmutableSandboxedEnvironment):
    """Sandbox mit begrenzten Rechenoperationen, ohne globale Funktionen, mit fester Filterliste."""

    intercepted_binops = frozenset({"*", "**", "//", "%", "+", "-", "/"})

    def __init__(self) -> None:
        # optimized=False: Jinja rechnet konstante Ausdrücke sonst schon beim Übersetzen aus
        super().__init__(autoescape=False, undefined=Undefined, optimized=False)
        self.globals.clear()
        self.filters = {name: jinja_filters.FILTERS[name] for name in SAFE_FILTERS}
        self.filters.update({"join": _join, "replace": _replace})

    def call_binop(self, context, operator: str, left: Any, right: Any) -> Any:
        _check_binop(operator, left, right)
        result = super().call_binop(context, operator, left, right)
        _check_int(result)
        return result

    def call(__self, __context, __obj, *args, **kwargs):  # noqa: N805 - Signatur wie in Jinja
        if isinstance(__obj, Undefined):
            raise SecurityError(f"Funktion '{__obj._undefined_name}' gibt es nicht")
        target = getattr(__obj, "__wrapped__", __obj)
        owner = getattr(target, "__self__", None)
        name = getattr(target, "__name__", "")
        allowed = next((names for kind, names in SAFE_METHODS.items() if isinstance(owner, kind)), frozenset())
        if name not in allowed:
            raise SecurityError(f"Aufruf von '{name or type(__obj).__name__}' ist nicht erlaubt")
        result = super().call(__context, __obj, *args, **kwargs)
        if _sized(result) and len(result) > MAX_SEQUENCE * 2:
            raise _too_large()
        return result


_ENV = MappingEnvironment()


# Prüfen ---------------------------------------------------------------------------------
def _walk(node: nodes.Node) -> None:
    if isinstance(node, (nodes.Template, nodes.Output, nodes.TemplateData, nodes.Helper)):
        pass
    elif not isinstance(node, nodes.Expr):
        raise MappingError("Nur Ausdrücke in {{ … }} sind erlaubt, keine {% … %}-Anweisungen")
    if isinstance(node, nodes.Filter) and node.name not in _ENV.filters:
        raise MappingError(f"Filter '{node.name}' ist nicht erlaubt")
    if isinstance(node, nodes.Test) and node.name not in _ENV.tests:
        raise MappingError(f"Test '{node.name}' gibt es nicht")
    for child in node.iter_child_nodes():
        _walk(child)


@lru_cache(maxsize=512)
def _parse(source: str) -> nodes.Template:
    if len(source) > MAX_TEMPLATE_STRING:
        raise MappingError(f"Vorlagen-String zu lang (höchstens {MAX_TEMPLATE_STRING} Zeichen)")
    if "{%" in source or "{#" in source:
        raise MappingError("Nur Ausdrücke in {{ … }} sind erlaubt, keine {% … %}-Anweisungen oder {# … #}-Kommentare")
    try:
        tree = _ENV.parse(source)
    except TemplateError as exc:
        raise MappingError(f"Vorlage '{source[:60]}': {exc}") from exc
    except RecursionError as exc:
        raise MappingError(f"Vorlage '{source[:60]}': zu tief verschachtelt") from exc
    _walk(tree)
    return tree


def _strings(template: Any, depth: int = 0):
    if depth > 32:
        raise MappingError("Mapping zu tief verschachtelt")
    if isinstance(template, str):
        yield template
    elif isinstance(template, list):
        for item in template:
            yield from _strings(item, depth + 1)
    elif isinstance(template, dict):
        for value in template.values():
            yield from _strings(value, depth + 1)


def check_template(template: Any) -> None:
    """Prüft eine Vorlage, ohne sie auszuführen. Wirft MappingError mit verständlicher Meldung."""
    for source in _strings(template):
        if "{{" in source or "{%" in source or "{#" in source:
            _parse(source)


# Rendern (im Render-Prozess) --------------------------------------------------------------
@lru_cache(maxsize=512)
def _compiled(source: str):
    single = _SINGLE_EXPR.match(source)
    if single and "{{" not in single.group(1):
        return True, _ENV.compile_expression(single.group(1), undefined_to_none=True)
    return False, _ENV.from_string(_parse(source))


def _render_string(template: str, context: dict[str, Any]) -> Any:
    if "{{" not in template and "{%" not in template and "{#" not in template:
        return template
    try:
        _parse(template)
        is_expression, compiled = _compiled(template)
        if is_expression:
            value = compiled(**context)
            return None if isinstance(value, Undefined) else value
        return compiled.render(**context)
    except (TemplateError, ArithmeticError, TypeError, ValueError) as exc:
        if isinstance(exc, MappingError):
            raise
        raise MappingError(f"Vorlage '{template[:60]}': {exc}") from exc


def _render(template: Any, context: dict[str, Any], depth: int = 0) -> Any:
    if depth > 32:
        raise MappingError("Mapping zu tief verschachtelt")
    if isinstance(template, str):
        return _render_string(template, context)
    if isinstance(template, list):
        return [_render(item, context, depth + 1) for item in template]
    if isinstance(template, dict):
        return {str(key): _render(value, context, depth + 1) for key, value in template.items()}
    return template


def render_mapping_local(template: Any, context: dict[str, Any]) -> Any:
    """Rendert im aktuellen Prozess. Nur im Render-Prozess und für Tests aufrufen."""
    result = _render(template, context)
    try:
        size = len(json.dumps(result, ensure_ascii=False, default=str).encode("utf-8"))
    except (TypeError, ValueError, RecursionError) as exc:
        raise MappingError("Ergebnis lässt sich nicht als JSON darstellen") from exc
    if size > MAX_PAYLOAD_BYTES:
        raise MappingError(f"Ergebnis zu groß (höchstens {MAX_PAYLOAD_BYTES // 1000} kB)")
    return result


# Öffentliche Schnittstelle ---------------------------------------------------------------
def render_mapping(template: Any, context: dict[str, Any]) -> Any:
    """Prüft die Vorlage und rendert sie im abgeschotteten Render-Prozess (mit Zeit- und Speichergrenze)."""
    from .render_worker import render_isolated

    check_template(template)
    if not any("{{" in s for s in _strings(template)):
        return template  # nichts zu rendern
    return render_isolated(template, context)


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


__all__ = [
    "MAX_PAYLOAD_BYTES",
    "MappingError",
    "build_payload",
    "check_template",
    "default_payload",
    "render_mapping",
    "render_mapping_local",
]
