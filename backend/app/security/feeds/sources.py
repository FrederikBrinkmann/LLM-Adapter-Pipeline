"""Quellen der Sperrlisten mit Lizenz und Einschätzung zur kommerziellen Nutzung (Stand 2026-12-23).

Standardmäßig an sind nur Quellen, deren Lizenz kommerzielle Nutzung eindeutig erlaubt (CC0,
CC BY-SA mit Namensnennung; Lizenzseiten am 2026-12-23 geprüft). Alles Unklare und alles mit
kostenpflichtiger Lizenz für kommerzielle Filter (Spamhaus, URIBL, abuse.ch, OpenPhish) bleibt aus.
Nur Quellen mit enabled=True werden geladen. Die übrigen stehen hier mit Begründung, damit niemand
sie ungeprüft nachträgt. Übersicht auch in docs/sicherheit.md.
"""
from __future__ import annotations

from dataclasses import dataclass

# Arten von Listen; je Art ein sortierter Datenbestand
KINDS = ("phishing", "malware", "adult", "disposable")


@dataclass(frozen=True)
class Feed:
    name: str
    kind: str
    url: str
    format: str  # domains | hosts | tar:<pfad in der Datei>
    license: str
    commercial_use: str
    enabled: bool
    note: str = ""
    max_bytes: int = 100_000_000


FEEDS: tuple[Feed, ...] = (
    Feed("phishing_database", "phishing", "https://phish.co.za/latest/phishing-domains-ACTIVE.txt", "domains",
         "MIT für das Repository (Phishing.Database, Mitchell Krog u. a.); für die Daten-Dateien nicht ausdrücklich",
         "unklar", False, "erst aktivieren, wenn die Lizenz der Daten-Dateien geklärt ist"),
    Feed("ut1_phishing", "phishing", "https://dsi.ut-capitole.fr/blacklists/download/phishing.tar.gz",
         "tar:phishing/domains", "CC BY-SA 4.0 (Université Toulouse Capitole, Fabrice Prigent)",
         "erlaubt mit Namensnennung; Weitergabe der Liste nur unter gleicher Lizenz", True),
    Feed("ut1_malware", "malware", "https://dsi.ut-capitole.fr/blacklists/download/malware.tar.gz",
         "tar:malware/domains", "CC BY-SA 4.0 (Université Toulouse Capitole, Fabrice Prigent)",
         "erlaubt mit Namensnennung; Weitergabe der Liste nur unter gleicher Lizenz", True),
    Feed("ut1_adult", "adult", "https://dsi.ut-capitole.fr/blacklists/download/adult.tar.gz",
         "tar:adult/domains", "CC BY-SA 4.0 (Université Toulouse Capitole, Fabrice Prigent)",
         "erlaubt mit Namensnennung; Weitergabe der Liste nur unter gleicher Lizenz", True, max_bytes=300_000_000),
    Feed("disposable_email_domains", "disposable",
         "https://raw.githubusercontent.com/disposable-email-domains/disposable-email-domains/main/"
         "disposable_email_blocklist.conf", "domains", "CC0 1.0", "erlaubt", True),
    # Nicht verwendet ---------------------------------------------------------------------------
    Feed("urlhaus", "malware", "https://urlhaus-api.abuse.ch/v2/files/exports/<AUTH-KEY>/recent.csv", "domains",
         "abuse.ch Fair-Use-Grundsätze (keine freie Lizenz angegeben)",
         "kommerziell ggf. kostenpflichtiges Abo; Auth-Key nötig", False,
         "erst nach Klärung mit abuse.ch aktivieren"),
    Feed("openphish_community", "phishing", "https://openphish.com/feed.txt", "domains",
         "OpenPhish Terms of Use", "nicht erlaubt ohne schriftliche Zustimmung", False),
    Feed("stevenblack_porn", "adult", "https://raw.githubusercontent.com/StevenBlack/hosts/master/alternates/porn-only/hosts",
         "hosts", "MIT für das Repository; Einzelquellen der Erweiterung ohne einheitliche Lizenz",
         "unklar", False, "Einzelquellen (bigdargon, clefspeare13, sinfonietta, tiuxo ...) nicht geprüft"),
    Feed("oisd_nsfw", "adult", "https://nsfw.oisd.nl/domainswild", "domains", "GPL-3.0",
         "interner Abgleich vermutlich zulässig, Copyleft bei Weitergabe; juristisch prüfen", False),
)


def enabled_feeds() -> list[Feed]:
    return [f for f in FEEDS if f.enabled]


__all__ = ["FEEDS", "KINDS", "Feed", "enabled_feeds"]
