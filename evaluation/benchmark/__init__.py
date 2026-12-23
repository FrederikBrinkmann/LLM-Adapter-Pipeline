"""Interne Evaluation der Inbound-Pipeline mit eigenen und öffentlichen, gelabelten Datensätzen.

Zwei Spuren:
- Extraktion: Mail -> Kategorie und Felder, gemessen über die echte Pipeline (backend.app.pipeline.analyze)
- PII-Erkennung: Mail -> Spans personenbezogener Daten (für die Pseudonymisierung vor dem LLM)

Einstieg: ``python -m evaluation.benchmark.cli --help`` (siehe evaluation/README.md).
Bewusst keine Importe hier, damit einzelne Teile ohne Backend-Abhängigkeiten laufen.
"""
