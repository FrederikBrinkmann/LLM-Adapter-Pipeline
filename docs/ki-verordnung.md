# Inbound Lab und die KI-Verordnung (EU) 2024/1689

**Entwurf zur Selbsteinschätzung, juristisch prüfen.** Diese Seite beschreibt, wie Inbound Lab gebaut
ist und wie wir es danach einordnen. Sie ist keine Rechtsberatung und ersetzt nicht die Prüfung durch
eine Anwältin oder einen Anwalt, insbesondere nicht für den Einsatz bei einem bestimmten Kunden.

## Was das System tut

Inbound Lab liest eingehende Mails, ordnet sie einer Kategorie eines Anwendungsfalls zu und liest
festgelegte Felder aus (z. B. Bestellnummer, Schadennummer, IBAN). Das Ergebnis geht an ein Zielsystem
des Kunden (Ticketsystem, ERP). Das Sprachmodell füllt dabei nur ein festes JSON-Schema aus; es hat keine
Werkzeuge und keine Rechte. Fester Code prüft die Werte, Menschen geben frei, was unsicher ist oder hohes
Risiko hat. Antworten an Absender entstehen nur als Entwurf; gesendet wird nur nach Bestätigung eines
Menschen.

## Rollen

- **RAUM5** stellt Inbound Lab bereit (Anbieter des KI-Systems im Sinne von Art. 3 Nr. 3) und nutzt
  Sprachmodelle anderer Anbieter (KI-Modelle mit allgemeinem Verwendungszweck, Kapitel V; deren Pflichten
  liegen bei den Modellanbietern).
- **Kunden** setzen Inbound Lab für ihre Mails ein (Betreiber, Art. 3 Nr. 4).
- Wer einen Anwendungsfall so einrichtet, dass er unter Anhang III fällt, oder das System wesentlich
  verändert, kann selbst Anbieter eines Hochrisiko-Systems werden (Art. 25). Deshalb begrenzen die
  Nutzungsbedingungen den Zweck (§ 5a, siehe unten).

## Kein Hochrisiko-System: Art. 6 Abs. 3 (Selbsteinschätzung)

Anhang III nennt u. a. Beschäftigung und Personalmanagement (Nr. 4), Zugang zu wesentlichen privaten
Dienstleistungen wie Kreditwürdigkeit und Risikobewertung in Lebens- und Krankenversicherung (Nr. 5).
Mails zu solchen Themen können in Inbound Lab ankommen (z. B. eine Bewerbung im allgemeinen Postfach).

Unsere Einschätzung: Inbound Lab ist im vorgesehenen Einsatz **kein Hochrisiko-System**, weil

1. es nicht in einem der Bereiche von Anhang III bestimmungsgemäß eingesetzt wird (Zweckbestimmung in
   den Nutzungsbedingungen, verbotene Verwendungen ausdrücklich ausgeschlossen), und
2. selbst wo eine Mail einen solchen Bereich berührt, die Ausnahme nach **Art. 6 Abs. 3 Buchst. a**
   greift: Das System führt eine **eng gefasste Verfahrensaufgabe** aus. Es wandelt unstrukturierte
   Mails in strukturierte Daten um und sortiert sie vor, wie Erwägungsgrund 53 es als Beispiel nennt
   („unstrukturierte Daten in strukturierte Daten umwandeln“, „eingehende Dokumente in Kategorien
   einordnen“). Es bewertet keine Personen, trifft keine Entscheidung und bereitet keine vor, die über
   die Weiterleitung an die richtige Stelle hinausgeht.
3. **Kein Profiling** natürlicher Personen (Art. 6 Abs. 3 letzter Unterabsatz): Es entsteht kein Bild
   einer Person aus mehreren Mails; jede Mail wird für sich verarbeitet. Die einzigen Bezüge zu früheren
   Vorgängen sind Sicherheitsprüfungen (bekannte IBAN eines Absenders, erster Kontakt einer Domain), die
   Betrug abwehren und nie zu Lasten des Absenders entscheiden, sondern nur eine menschliche Prüfung
   auslösen.

Nach Art. 6 Abs. 4 ist diese Einschätzung vor dem Inverkehrbringen zu dokumentieren und auf Verlangen
vorzulegen; die Registrierung nach Art. 49 Abs. 2 ist zu prüfen. **Offen, juristisch zu klären:** ob die
Registrierung nötig ist und ob die Leitlinien der Kommission zu Art. 6 (Art. 6 Abs. 5) die Einordnung
bestätigen.

## Verbotene Verwendungen (Nutzungsbedingungen § 5a)

Kunden dürfen Inbound Lab nicht einsetzen, um

- Bewerberinnen und Bewerber auszuwählen, zu filtern oder zu bewerten, oder Beschäftigte zu überwachen
  oder zu bewerten (Anhang III Nr. 4),
- die Kreditwürdigkeit natürlicher Personen zu prüfen oder eine Bonität zu bewerten (Nr. 5 Buchst. b),
- Risiken oder Preise in der Lebens- oder Krankenversicherung für natürliche Personen zu bewerten
  (Nr. 5 Buchst. c),
- Profile natürlicher Personen zu bilden oder Personen nach Verhalten, Herkunft oder anderen Merkmalen
  einzustufen,
- verbotene Praktiken nach Art. 5 umzusetzen.

Wer es trotzdem tut, wird nach Art. 25 Abs. 1 selbst Anbieter mit allen Pflichten für Hochrisiko-Systeme.

## Transparenz: Art. 50

- **Art. 50 Abs. 1** (Interaktion mit Menschen): Inbound Lab chattet nicht mit Absendern; Antworten gehen
  nur nach menschlicher Prüfung hinaus. Wir sehen hier keine Pflicht, kennzeichnen aber trotzdem (unten).
- **Art. 50 Abs. 2** (maschinenlesbare Kennzeichnung erzeugter Texte) gilt für Anbieter von Systemen, die
  Text erzeugen. Antwortentwürfe sind erzeugter Text. Inbound Lab kennzeichnet ausgehende Mails, deren
  Entwurf vom Modell stammt, im Kopf:
  `X-RAUM5-AI-Assisted: draft-generated; model=<id>; human-approved=true` und `Auto-Submitted: no`
  (je Mandant abschaltbar, Standard an). Eine sichtbare Zeile „Mit KI-Unterstützung erstellt“ ist
  wählbar (Standard aus). Ob eine Ausnahme greift (unterstützende Funktion ohne wesentliche Änderung,
  Art. 50 Abs. 2; menschliche Prüfung und redaktionelle Verantwortung, Abs. 4, dort für veröffentlichte
  Texte), ist offen; wir kennzeichnen dennoch, weil es wenig kostet und Vertrauen schafft.
- In der Oberfläche heißt ein solcher Entwurf „KI-Entwurf“, bis ein Mensch ihn bearbeitet oder sendet.
  Das Protokoll hält fest, ob ein gesendeter Text vom Modell stammt und von welchem.

## KI-Kompetenz: Art. 4

Seit 2. Februar 2025 müssen Anbieter und Betreiber dafür sorgen, dass ihre Leute ausreichend KI-Kompetenz
haben. Für Kunden heißt das konkret:

- Wer Vorgänge prüft, weiß, dass das Modell sich irren kann, und vergleicht Werte mit der Mail (die
  Oberfläche zeigt Belegstellen und markiert Werte, die nicht in der Mail stehen).
- Wer Bankdaten freigibt, kennt die Regel „zweiter Kanal“ und das Vier-Augen-Prinzip.
- Wer Antworten sendet, liest den Entwurf vollständig; „KI-Entwurf“ heißt: noch nicht geprüft.
- Admins wissen, was die Freigabe eines externen Modells bedeutet (Datenort, Drittland).

Vorschlag für Kunden: eine kurze Einweisung (30 Minuten) vor dem ersten echten Postfach, mit diesen
Punkten und den Seiten „Sicherheit“ und „Datenschutz“; Teilnahme festhalten.

## Menschliche Aufsicht und Protokoll

Auch ohne Hochrisiko-Pflicht ist Inbound Lab auf Aufsicht gebaut: Schwellen und „immer prüfen“ je
Kategorie, Quarantäne bei Anweisungsversuchen, Vier-Augen-Prinzip bei hohem Risiko, nie automatisches
Senden, Zahlen oder Löschen. Das Protokoll hält Freigaben, Korrekturen, Neueinordnungen, Modellfreigaben
und Löschungen fest (ohne Mail-Inhalte).

## Zeitplan

- Art. 4 und Art. 5: seit 2. Februar 2025.
- Kapitel V (Modelle mit allgemeinem Verwendungszweck): seit 2. August 2025, Pflicht der Modellanbieter.
- Art. 50 und die meisten übrigen Pflichten: ab 2. August 2026.
- Hochrisiko nach Anhang III: ab 2. August 2026 (Änderungen durch das „Digital Omnibus“-Paket der
  Kommission sind möglich; Stand prüfen).

Siehe auch: [sicherheit.md](sicherheit.md) und die Nutzungsbedingungen (`frontend/public/agb.html`).
