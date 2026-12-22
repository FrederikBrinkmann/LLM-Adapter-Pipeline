# Monitoring-Ereignisse (Vertrag v1 und v2)

Inbound Lab schreibt für das Server-Monitoring knappe Betriebsereignisse als JSON-Zeilen. Diese Datei
beschreibt den Vertrag. Code: `backend/app/monitoring.py`, Tests: `tests/test_monitoring.py`.

## Ablage

- Geschrieben wird nur, wenn `LLM_PIPELINE_MONITORING_EVENTS_DIR` gesetzt ist. Ohne die Variable entsteht keine Datei.
- Pfad: `$LLM_PIPELINE_MONITORING_EVENTS_DIR/<component>/events.log` mit `component` = `api` oder `worker`.
  Der Dienst `mail_ingest` schreibt als `worker` (gleiche Datei, Rotation unter derselben Dateisperre).
- Auf dem Server: `/var/log/monitoring-inbound/api/events.log` und `/var/log/monitoring-inbound/worker/events.log`.
- Rotation bei 5 MiB nach `events.log.1`. Es gibt genau eine Vorgängerdatei; die ältere wird überschrieben.
- Neben den Logs liegt eine leere Sperrdatei `.lock` (Rotation unter Dateisperre, mehrere Prozesse).
- Dateirechte: Ordner `0750`, Datei `0640`. Der Container läuft als uid 10001.

## Zeilen

- Eine Zeile pro Ereignis, UTF-8 ohne Sonderzeichen (reines ASCII), höchstens 256 Bytes, mit `\n` abgeschlossen.
- Schlüssel in genau der angegebenen Reihenfolge, keine weiteren Schlüssel, keine Leerzeichen.
- `v` ist `1` für die Ereignisse aus v1 und `2` für die mit v2 hinzugekommenen (`mail_poll`, `mail_out`).
  Die Formen aus v1 bleiben unverändert. Zahlen sind nichtnegative Ganzzahlen.
- **Kein Freitext:** keine Fehlermeldungen, URLs, IP-Adressen, E-Mail-Adressen, Namen, Benutzer- oder
  Mandanten-IDs, Mail-Inhalte, Tokens oder Codes. Eine Zeile, die nicht exakt einer Form entspricht,
  wird verworfen und nicht geschrieben.
- Kein Zeitstempel in der Zeile; der Sammler nimmt die Lesezeit.

| Komponente | Ereignis | Form |
|---|---|---|
| `worker` | Vorgang abgeschlossen | `{"v":1,"event":"job","outcome":"delivered\|review\|failed","duration_ms":int,"provider":"mock\|openai\|mistral\|ionos\|ollama"}` |
| `worker` | Zustellversuch | `{"v":1,"event":"delivery","outcome":"ok\|failed\|retry","connector":"demo\|rest\|webhook"}` |
| `api` | Anmeldung | `{"v":1,"event":"auth","outcome":"login\|signup\|invite_accepted\|denied\|logout"}` |
| `api` | HTTP-Minute | `{"v":1,"event":"http","window_s":60,"requests":int,"server_errors":int,"slow":int}` |
| `worker` | Warteschlange | `{"v":1,"event":"queue","pending":int,"oldest_s":int}` |
| `worker` | Postfach abgerufen (v2) | `{"v":2,"event":"mail_poll","outcome":"ok\|failed","protocol":"imap\|pop3","imported":int}` |
| `api` | Antwort ins Postfach oder gesendet (v2) | `{"v":2,"event":"mail_out","action":"draft\|send","outcome":"ok\|failed"}` |

### Bedeutung

- **job**: `review` = landet in der Prüfung, `delivered` = an alle Zielsysteme zugestellt, `failed` =
  Verarbeitung oder Zustellung endgültig fehlgeschlagen. `duration_ms` misst vom Eingang bis zu diesem
  Ergebnis. Ein Vorgang, der erst geprüft und später freigegeben wird, erzeugt zuerst `review` und
  danach `delivered` oder `failed`. `provider`: Mistral und IONOS werden an der Adresse erkannt, andere
  OpenAI-kompatible Endpunkte zählen als `openai`.
- **delivery**: je Zustellversuch. `retry` = vorübergehender Fehler, es folgt ein neuer Versuch.
- **auth**: `signup` = erste Anmeldung mit einem neuen Konto, `login` = weitere Anmeldung (auch im
  Passwort-Modus), `invite_accepted` = Einladung angenommen, `denied` = Anmeldung abgelehnt (abgelehnte
  AGB, abgelaufener Anmeldevorgang, Team-Konto ohne Freigabe, deaktiviertes Konto, falsches Passwort,
  ungültige Antwort von Keycloak),
  `logout` = abgemeldet oder Konto gelöscht.
- **http**: einmal pro Minute, nur wenn es Anfragen gab. `server_errors` = Antworten mit Status 5xx,
  `slow` = Anfragen über 2 Sekunden. `/health` zählt nicht mit.
- **queue**: einmal pro Minute je Worker-Prozess. `pending` = wartende Vorgänge plus offene Zustellungen,
  `oldest_s` = Alter des ältesten davon in Sekunden (0, wenn nichts wartet). Bei mehreren Workern
  schreibt jeder eine eigene Zeile.
- **mail_poll**: je Abruf eines Postfachs durch `mail_ingest`. `imported` = neu angelegte Vorgänge,
  `failed` = Anmeldung, Verbindung oder Ordner fehlgeschlagen (der Grund steht nur am Postfach, nicht
  im Ereignis). Abrufe ohne neue Mails erzeugen `ok` mit `imported` 0.
- **mail_out**: je Versuch, eine Antwort aus der Oberfläche heraus abzulegen oder zu senden.
  `draft` = Entwurf per IMAP im Entwurfsordner abgelegt, `send` = Antwort oder Nachfrage über das SMTP
  des Postfachs gesendet (Nachfragen über den globalen SMTP-Zugang zählen nicht). Automatisch wird nie
  gesendet; jede Zeile geht auf die Aktion eines Menschen zurück.

## Lebenszeichen

Der Sammler fragt `https://raum5.tech/inbound/app/api/health` ab (Backend über den frontend-Container).
Der frontend-Container selbst antwortet unter `/health` (intern `http://frontend:5173/health`).

## Änderungen

Neue Ereignisse oder Werte erhöhen die Version (`v`). Innerhalb einer Version ändert sich nichts an den Formen.

- **v2**: neue Ereignisse `mail_poll` und `mail_out` (Mail-Konten). Die Version steht je Ereignis in der
  Zeile; die v1-Ereignisse behalten `"v":1`. Ein Sammler, der nur v1 kennt, verwirft die neuen Zeilen.
