# Kanäle: Eingang und Ausgang

Code: `backend/app/channels/`. Ein Kanal verbindet ein Postfach (oder später einen anderen Dienst) mit
der Pipeline. Die Pipeline selbst kennt keine Protokolle; sie bekommt Rohnachrichten und legt Vorgänge an.

## Bausteine

| Baustein | Aufgabe | Heute |
|---|---|---|
| `Source` | holt neue Nachrichten ab einem gespeicherten Stand (`cursor`) | `ImapSource`, `Pop3Source` |
| `Store` | legt eine fertige Nachricht in einem Ordner ab (Entwurf, Gesendet) | `ImapStore` |
| `Sender` | verschickt eine fertige Nachricht an ausdrücklich genannte Empfänger | `SmtpSender` |

- `SOURCES` und `SENDERS` in `channels/__init__.py` ordnen Typen (`imap`, `pop3`, `smtp`) den Klassen zu.
- `Source.fetch(cursor, limits)` liefert `InboundItem`s. Jedes trägt den Stand **nach** diesem Element;
  `poll_mailbox` speichert ihn nach jedem angelegten Vorgang. Bricht ein Abruf ab, geht es beim nächsten
  Mal an derselben Stelle weiter, ohne Lücken und ohne Duplikate (Duplikate fängt zusätzlich die
  Message-ID je Postfach ab).
- Ein Element ohne `raw`, aber mit `skipped` (z. B. „zu groß“), wird übersprungen; der Grund landet als
  Hinweis am Postfach.
- `FetchLimits`: Tage beim ersten Abruf, Höchstzahl je Abruf, Höchstgröße je Nachricht.
- `check()` prüft Anmeldung und Ordner, ohne etwas zu verändern („Verbindung testen“).
- Fehler sind `ChannelError` mit festen Texten. Meldungen der Bibliotheken (imaplib, poplib, smtplib)
  gelangen nie in Antworten, Protokoll oder `last_error`, denn sie können Server-Antworten mit
  Benutzernamen oder Teilen der Anmeldung enthalten.

## Sicherheit der Verbindungen

- Nur TLS: `ssl` (implizit) oder `starttls` (Pflicht, sonst Abbruch). Klartext gibt es nicht.
- Zertifikate werden immer geprüft (`ssl.create_default_context()`, mindestens TLS 1.2), Zeitlimit 30 s.
- Der Hostname wird über `net_guard` aufgelöst; private und interne Adressen nur mit
  `LLM_PIPELINE_ALLOW_PRIVATE_TARGETS`. Verbunden wird mit der geprüften Adresse, SNI und Zertifikat
  gelten weiter für den Hostnamen (kein DNS-Rebinding).
- Befehlssperre (`channels/connect.py`): Die Verbindungsklassen prüfen **jeden** Befehl vor dem Senden.
  - IMAP: nie `SELECT` (nur `EXAMINE`, also nur lesend), nie `STORE`, `EXPUNGE`, `MOVE`, `COPY`, `DELETE`,
    `RENAME`, `CREATE`, `CLOSE` und Ähnliches, auch nicht als `UID …`. Nachrichten werden mit
    `BODY.PEEK[]` gelesen, damit sie nicht als gelesen markiert werden. `APPEND` ist nur in
    `ImapStore.append` für genau einen Aufruf erlaubt.
  - POP3: nie `DELE`. Gelesen wird mit `UIDL`, `LIST`, `TOP` und `RETR`; am Ende `QUIT`.
  - Ein gesperrter Befehl löst `ReadOnlyViolation` aus und erreicht den Server nicht.

## Stand (cursor)

- IMAP: `{"uidvalidity": …, "last_uid": …}`. Ändert sich `UIDVALIDITY` (Ordner neu angelegt, Umzug beim
  Anbieter), beginnt der Abruf neu im Zeitfenster des ersten Abrufs; schon bekannte Mails erkennt die
  Message-ID (ohne Message-ID ein Hash der Rohdaten).
- POP3: `{"seen": [Schlüssel aus UIDL]}`, gekürzt auf Schlüssel, die noch auf dem Server liegen. Beim
  ersten Abruf werden die neuesten Nachrichten per `TOP n 0` nach Datum geprüft, bis eine älter als das
  Zeitfenster ist.

## Ein neuer Kanal, z. B. Matrix (nicht umgesetzt)

Matrix würde als Paar aus `Source` und `Sender` dazukommen, ohne die Pipeline zu ändern:

1. `channels/matrix.py` mit `MatrixSource` und `MatrixSender`, eingetragen in `SOURCES`/`SENDERS` unter
   `matrix`.
2. **Eingang**: `fetch()` ruft `/sync` (oder `/rooms/{id}/messages`) mit dem `next_batch`-Token als Stand
   auf, nur für freigegebene Räume. Aus jedem Ereignis `m.room.message` entsteht eine Nachricht im
   RFC-5322-Format (Absender = Matrix-ID, Betreff = Raumname, Message-ID = Event-ID), damit
   `parse_message` und `ingest_parsed` unverändert bleiben. Alternativ eine eigene `ParsedMail`-Fabrik.
3. **Ausgang**: `send()` schickt `m.room.message` in den Raum, aus dem der Vorgang stammt; „Antwort nur an
   den Absender“ heißt dort „nur in diesen Raum“, Thread über `m.relates_to`.
4. **Konto**: Homeserver-URL (über `net_guard` geprüft), Zugangstoken verschlüsselt wie die Passwörter,
   Raum-Liste als Freigabe. Ein Lese-Modus entspricht einem Token ohne Schreibrecht bzw. einer Sperre der
   Sende-Endpunkte, analog zur Befehlssperre.
5. **Datenmodell**: Das Postfach hat schon `protocol`; für Matrix kämen ein Wert `matrix` und Felder für
   Homeserver und Räume dazu, oder eine eigene Tabelle „Kanal“, wenn weitere Dienste folgen.
6. Ende-zu-Ende-verschlüsselte Räume bräuchten eine Bibliothek mit Olm/Megolm und Schlüsselablage;
   das wäre eine eigene Entscheidung (und Datenschutzprüfung).
