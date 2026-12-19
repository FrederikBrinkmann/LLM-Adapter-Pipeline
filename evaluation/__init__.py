"""
Evaluation Framework für LLM-Pipeline.

Dieses Modul dient zur systematischen Evaluation verschiedener LLM-Modelle
bei der Extraktion strukturierter Daten aus Versicherungs-E-Mails.

Usage:
    # Synthetische E-Mails generieren (einmalig)
    python -m evaluation.datengenerierung.generate_dataset

    # Evaluation durchführen
    python -m evaluation.runner

    # Report generieren
    python -m evaluation.report
"""

# Bewusst keine Importe hier: `python -m evaluation.runner` soll ohne Nebenwirkungen starten.
