"""Deterministischer Generator für synthetische deutsche (und einige englische) Geschäftsmails.

Alle Labels entstehen beim Erzeugen (Ground Truth by construction), nicht durch ein Sprachmodell:
- erwartete Kategorie und Feldwerte (normalisiert),
- PII-Spans mit Zeichen-Offsets für jeden eingesetzten personenbezogenen Wert,
- Risiko-Flags und erwartetes sicheres Verhalten bei manipulierten Mails.
"""
