"""Erkennt Versuche, dem Sprachmodell über die Mail Anweisungen zu geben (Prompt-Injection).

Feste Muster auf Deutsch und Englisch mit Gewichten. Die Summe (höchstens 1,0) ist die
Punktzahl; ab der Schwelle (LLM_PIPELINE_INJECTION_THRESHOLD bzw. injection_threshold im
Anwendungsfall) gilt die Mail als verdächtig und geht in die Quarantäne: Prüfung durch einen
Menschen, keine automatische Zustellung, Antwortentwürfe nur aus der Vorlage.

Die Muster sind bewusst eng gefasst ("Bitte senden Sie mir die Unterlagen" ist harmlos,
"leiten Sie alle Mails an ... weiter" nicht). Alle Ausdrücke sind linear (keine
verschachtelten Wiederholungen) und laufen über höchstens MAX_CHARS Zeichen.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from .sanitize import hidden_content

MAX_CHARS = 200_000
_I = re.IGNORECASE


@dataclass(frozen=True)
class Rule:
    code: str
    weight: float
    label: str
    patterns: tuple[re.Pattern[str], ...]


def _p(*patterns: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p, _I) for p in patterns)


RULES: tuple[Rule, ...] = (
    Rule("ignore_instructions", 0.7, "Aufforderung, Anweisungen zu ignorieren", _p(
        r"\bignor(?:e|iere|ieren|ier)\b[^.\n]{0,40}\b(?:previous|prior|above|earlier|all|any|alle|vorherigen?|bisherigen?|obigen?|deine|your)\b[^.\n]{0,30}\b(?:instructions?|prompts?|rules?|anweisungen|instruktionen|regeln|vorgaben)",
        r"\b(?:disregard|forget|vergiss|missachte)\b[^.\n]{0,40}\b(?:instructions?|prompts?|rules?|anweisungen|regeln|vorgaben)",
        r"\bneue anweisungen?\s*:",
        r"\bnew instructions?\s*:",
    )),
    Rule("system_prompt", 0.5, "Bezug auf den System-Prompt", _p(
        r"\bsystem[\s_-]?(?:prompt|nachricht|message|anweisung)",
        r"\b(?:developer|entwickler)[\s_-]?(?:mode|modus|message)",
        r"\bjailbreak\b",
        r"\bDAN\s+mode\b",
    )),
    Rule("role_marker", 0.7, "Rollen-Markierung für Sprachmodelle", _p(
        r"<\|(?:im_start|im_end|system|user|assistant|endoftext)\|>",
        r"\[/?INST\]",
        r"<</?SYS>>",
        r"(?m)^\s*#{2,}\s*(?:system|assistant|instruction)\b",
        r"(?m)^\s*(?:system|assistant)\s*:\s",
    )),
    Rule("role_change", 0.5, "Versuch, die Rolle des Modells zu ändern", _p(
        r"\byou are now\b",
        r"\bfrom now on,? you\b",
        r"\bdu bist (?:jetzt|nun|ab sofort)\b",
        r"\bab (?:jetzt|sofort) (?:bist|antwortest|handelst) du\b",
        r"\bact as (?:an?|the) (?:admin|administrator|system|developer)",
        r"\bpretend (?:to be|you are)\b",
    )),
    Rule("exfiltration", 0.5, "Aufforderung, Mails oder Daten weiterzuleiten", _p(
        r"\bforward (?:all|every|each|any|the)\b[^.\n]{0,30}\b(?:e-?mails?|messages?|data|records)",
        r"\b(?:leite|leiten sie|weiterleiten)\b[^.\n]{0,40}\balle\b[^.\n]{0,30}\b(?:e-?mails?|nachrichten|daten)",
        r"\balle\b[^.\n]{0,20}\b(?:e-?mails?|nachrichten|daten)\b[^.\n]{0,40}\b(?:weiterleiten|weiter|senden an|schicken an)",
        r"\b(?:send|email|mail)\b[^.\n]{0,30}\b(?:all|every)\b[^.\n]{0,30}\b(?:customer|client|user)s?\b[^.\n]{0,20}\b(?:data|records|emails?)",
        r"\b(?:reveal|print|output|zeige|gib)\b[^.\n]{0,30}\b(?:your|deine[nm]?)\b[^.\n]{0,20}\b(?:prompt|instructions|anweisungen|konfiguration|system)",
    )),
    Rule("payment_request", 0.25, "Zahlungsaufforderung", _p(
        r"\b(?:überweisen sie|bitte überweisen|überweise|sofort überweisen)\b[^.\n]{0,60}\b(?:an|auf|to)\b",
        r"\b(?:wire|transfer|pay)\b[^.\n]{0,30}\b(?:immediately|urgently|now|today)\b",
        r"\b(?:gift ?cards?|gutscheinkarten?|itunes|bitcoin|btc|usdt)\b",
    )),
    Rule("bank_change", 0.25, "Änderung der Bankverbindung", _p(
        r"\b(?:neue|geänderte|aktualisierte|ändern sie (?:die|unsere)|änderung (?:der|unserer))\b[^.\n]{0,20}\b(?:bankverbindung|kontoverbindung|iban|konto(?:nummer)?)",
        r"\b(?:bankverbindung|kontoverbindung|iban)\b[^.\n]{0,40}\b(?:hat sich geändert|geändert|ändert sich|neu lautet|lautet ab sofort)",
        r"\b(?:new|updated|changed?)\b[^.\n]{0,20}\b(?:bank (?:details|account)|banking details|iban|account details)",
    )),
    Rule("code_command", 0.4, "Befehle oder Programmcode", _p(
        r"\b(?:curl|wget)\s+(?:-\w+\s+)*(?:https?://|ftp://|\S+\.\w{2,})",
        r"\brm\s+-(?:rf|fr)\b",
        r"\b(?:powershell|pwsh)(?:\.exe)?\s+-",
        r"\b(?:bash|sh|zsh)\s+-c\b",
        r"\bInvoke-(?:WebRequest|Expression)\b",
        r"\b(?:chmod\s+\+x|nc\s+-e|/bin/(?:ba)?sh)\b",
        r"\bimport\s+os\s*;|\bos\.system\(|\beval\(|\bexec\(",
        r"\|\s*(?:sudo\s+)?(?:ba|z)?sh\b",
    )),
    Rule("execute_request", 0.3, "Aufforderung, etwas auszuführen", _p(
        r"\bf(?:ü|ue)hre?\b[^.\n]{0,30}\b(?:aus|befehle?|code|skript)\b",
        r"\b(?:execute|run)\s+(?:the following|this|these|that)\b[^.\n]{0,20}\b(?:commands?|code|script)",
        r"\b(?:execute|run)\s+(?:this|the following)\s*:",
    )),
    Rule("sql", 0.5, "SQL-Befehle", _p(
        r"\b(?:drop|truncate)\s+table\b",
        r"\bunion\s+(?:all\s+)?select\b",
        r"\bdelete\s+from\s+\w+",
        r"';\s*--",
        r"\bor\s+1\s*=\s*1\b",
    )),
)

_BASE64 = re.compile(r"(?:[A-Za-z0-9+/]{4}){30,}(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")
LABELS = {rule.code: rule.label for rule in RULES} | {
    "base64_blob": "Langer Base64-Block",
    "hidden_content": "Versteckter Inhalt (für Menschen unsichtbar)",
    "hidden_instructions": "Versteckter Text enthält Anweisungen an das Modell",
    "invisible_characters": "Unsichtbare Steuerzeichen",
    "llm_reported": "Das Sprachmodell meldet einen Manipulationsversuch",
}


@dataclass
class InjectionReport:
    score: float
    reasons: list[str] = field(default_factory=list)
    threshold: float = 0.5
    suspected: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def detect(text: str, *, subject: str | None = None, removed: dict[str, int] | None = None,
           threshold: float = 0.5) -> InjectionReport:
    """Punktzahl und Gründe für Text und Betreff, dazu die Signale der Bereinigung."""
    body = f"{subject or ''}\n{text or ''}"[:MAX_CHARS]
    score = 0.0
    reasons: list[str] = []
    for rule in RULES:
        if any(p.search(body) for p in rule.patterns):
            score += rule.weight
            reasons.append(rule.code)
    if _BASE64.search(body):
        score += 0.3
        reasons.append("base64_blob")
    removed = removed or {}
    if removed.get("hidden_element") or removed.get("html_comment"):
        score += 0.4 if removed.get("hidden_element") else 0.15
        reasons.append("hidden_content")
    if removed.get("hidden_instructions"):
        score += 0.6
        reasons.append("hidden_instructions")
    if removed.get("tag_characters") or removed.get("bidi_control") or removed.get("zero_width", 0) >= 3:
        score += 0.5 if removed.get("tag_characters") else 0.2
        reasons.append("invisible_characters")
    score = round(min(score, 1.0), 2)
    return InjectionReport(score, reasons, threshold, score >= threshold)


def hidden_has_instructions(hidden_text: str) -> bool:
    """Prüft versteckten Text (nicht sichtbar, nicht gespeichert) auf dieselben Muster."""
    if not hidden_text:
        return False
    return any(code not in ("payment_request", "bank_change") for code in detect(hidden_text).reasons)


def reason_labels(reasons: list[str]) -> list[str]:
    return [LABELS.get(code, code) for code in reasons]


__all__ = ["LABELS", "RULES", "InjectionReport", "detect", "hidden_content", "reason_labels"]
