"""Muster und Suchen über fremden Text bleiben auch bei bösartigen 100 kB unter einer Sekunde."""
from __future__ import annotations

import time

import pytest

from backend.app.llm.base import StructuredRequest
from backend.app.llm.providers import mock
from backend.app.pipeline.evidence import find_span
from backend.app.pipeline.values import InvalidValue, coerce
from backend.app.services.mail import strip_html
from backend.app.usecases.config import Condition, FieldDef
from backend.app.usecases.rules import matches

N = 100_000
ADVERSARIAL = [
    "a" * N,
    "a@" * (N // 2),
    "a." * (N // 2),
    "a@a" + ".a" * (N // 2),
    "a-" * (N // 2),
    "1" * 7 + " " * N,
    "1 " * (N // 2) + "x",
    "+1" * (N // 2),
    "1." * (N // 2),
    " \n" * (N // 2),
    "a " * (N // 2),
]


def _fast(fn, *args):
    started = time.monotonic()
    fn(*args)
    elapsed = time.monotonic() - started
    assert elapsed < 1.0, f"{fn.__name__}: {elapsed:.2f}s"


@pytest.mark.parametrize("text", ADVERSARIAL, ids=range(len(ADVERSARIAL)))
def test_mock_patterns_are_linear(text):
    for pattern in (mock._EMAIL, mock._PHONE, mock._DATE):
        _fast(pattern.search, text)
    request = StructuredRequest(system="", prompt="", schema={}, schema_name="extraction", context={
        "stage": "extract", "email_text": text,
        "fields": [{"name": "email", "type": "email"}, {"name": "telefon", "type": "phone"},
                   {"name": "datum", "type": "date"}],
    })
    _fast(mock._heuristic_extract, request)
    _fast(mock.normalize_text, text)


@pytest.mark.parametrize("text", ADVERSARIAL, ids=range(len(ADVERSARIAL)))
def test_find_span_is_bounded(text):
    for evidence in (
        "a " * 400 + "b",          # Leerraum-tolerante Suche, fast passend
        "a" * 299 + "b",           # unscharfe Suche, fast passend
        "aaaa bbbb " * 30,         # Anker ohne Treffer
        text[:5000] + "x",         # sehr langes Zitat
        "1 " * 140 + "2",
    ):
        _fast(find_span, evidence, text)


@pytest.mark.parametrize("text", ADVERSARIAL, ids=range(len(ADVERSARIAL)))
def test_value_checks_are_bounded(text):
    for ftype in ("email", "number", "integer", "date", "boolean", "string"):
        field = FieldDef(name="f", type=ftype)

        def run(value=text, field=field):
            try:
                coerce(field, value)
            except InvalidValue:
                pass

        _fast(run)
    for op in ("contains", "eq", "in", "gt"):
        _fast(matches, Condition(field="f", op=op, value=text[:1000]), {"f": text})


@pytest.mark.parametrize("html", [
    "<script" * 20_000,
    "<style>" + "a" * N,
    "<a" * (N // 2),
    "<br" + " " * N,
    "<p>" * (N // 3),
])
def test_strip_html_is_linear(html):
    _fast(strip_html, html)


def test_find_span_still_finds_quotes():
    text = "Unsere Police lautet\nVS-482913. Viele Grüße\n" + "Fülltext " * 10_000
    start, end = find_span("Police   lautet VS-482913", text)
    assert text[start:end] == "Police lautet\nVS-482913"
    assert find_span("VS-48291e", text) is not None  # Tippfehler im einzigen Wort
    assert find_span("Police lautet VS-999999", text) is None
