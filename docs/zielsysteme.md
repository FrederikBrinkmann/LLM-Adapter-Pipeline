# Zielsysteme aus Vorlagen

Unter **Zielsysteme > Aus Vorlage anlegen** gibt es Vorlagen für verbreitete Systeme. Eine Vorlage füllt
Adresse, Anmeldung, Verbindungstest und den Aufbau der Anfrage vor. Sie fragt nur nach dem, was je
Installation verschieden ist, z. B. der Adresse Ihrer Instanz und einem Zugriffstoken.

Technisch ist jede Vorlage ein Zielsystem vom Typ REST-API oder Webhook (`backend/app/connectors/templates.py`).
Damit gilt für Vorlagen dasselbe wie für alle Zielsysteme:

- **Kein Zugriff ins interne Netz.** Adressen werden beim Speichern und vor jeder Anfrage geprüft, die
  Anfrage geht an die geprüfte IP, Weiterleitungen werden nicht verfolgt.
- **Geheimnisse verschlüsselt.** Tokens, Passwörter und Adressen mit Signatur werden verschlüsselt gespeichert
  und nie zurückgegeben. Spiegelt ein Zielsystem ein Geheimnis in seiner Antwort, wird es geschwärzt, bevor
  die Antwort gespeichert oder angezeigt wird. Fehlermeldungen enthalten keine Geheimnisse.
- **Wiederholungen.** `408`, `425`, `429`, `5xx`, Zeitüberschreitung und Netzwerkfehler werden mit wachsendem
  Abstand wiederholt (bis zu 6 Versuche). Schickt das Zielsystem `Retry-After`, kommt der nächste Versuch
  nicht früher (höchstens nach einer Stunde). `401` und `403` sind endgültig: Zugangsdaten prüfen, dann den
  Vorgang von Hand erneut zustellen.
- **Freigaben bleiben in Inbound Lab.** Keine Vorlage wertet Antworten, Freigaben oder Befehle des
  Zielsystems aus. Was zugestellt wird, entscheiden die Regeln des Use-Cases und die Menschen in Inbound Lab.
- **Gespeichert ist, was gesendet wurde.** Die Anfrage wird beim Einplanen der Zustellung gebaut und so beim
  Vorgang abgelegt (Zustellungen > Payload).
- **Fester Aufbau.** Was eine Vorlage überträgt, ist Code mit einer Liste erlaubter Angaben, kein frei
  editierbares Mapping. Den Mailtext überträgt keine Vorlage.

## Verbindung testen

Der Knopf **Verbindung testen** prüft die Anmeldung, ohne etwas anzulegen, wenn das Zielsystem dafür eine
Adresse hat (z. B. Zammad `GET /api/v1/users/me`). Die Antwort des Zielsystems wird dabei nicht angezeigt.
Bei Webhooks ohne solche Adresse (Teams, n8n, Make) sendet der Test einen erkennbaren Testvorgang.

Über die API: `GET /api/connectors/templates` (Katalog mit Feldern und Hilfetexten),
`POST /api/connectors/from-template`, `PATCH /api/connectors/{id}/template`, `POST /api/connectors/{id}/check`.

## Zammad

| | |
|---|---|
| Anfrage | `POST {Adresse}/api/v1/tickets` |
| Anmeldung | Header `Authorization: Token token=…` (Profil > Token-Zugriff, Berechtigung `ticket.agent`) |
| Verbindungstest | `GET {Adresse}/api/v1/users/me` |
| Referenz | Ticketnummer (`number`) |

Je Vorgang entsteht ein Ticket in der eingestellten Gruppe. Kunde ist der Absender
(`customer_id: "guess:<adresse>"`, Zammad legt ihn bei Bedarf an); fehlt der Absender, gilt der eingestellte
Ersatz-Kunde. Der erste Artikel ist eine Notiz (`type: note`, intern einstellbar) mit Zusammenfassung,
ausgelesenen Feldern und dem Link zum Vorgang. Tags: Kategorie, `prio-<priorität>` und die weiteren Tags.
Priorität: niedrig → `1 low`, normal → `2 normal`, hoch und dringend → `3 high`.

## Microsoft Teams

| | |
|---|---|
| Anfrage | `POST` an die Adresse des Workflows |
| Anmeldung | Signatur in der Adresse (wird als Geheimnis gespeichert) |
| Verbindungstest | sendet eine Testkarte |

In Teams im Kanal unter **Workflows** die Vorlage „Post to a channel when a webhook request is received“
anlegen und die angezeigte Adresse in Inbound Lab eintragen.

Die Karte (Adaptive Card 1.4) ist **nur eine Benachrichtigung**: Überschrift, Betreff, Vorgangsnummer,
Kategorie, Priorität, ein Risikohinweis (z. B. „Mail kündigt eine neue Bankverbindung an“) und ein Link
zum Vorgang in Inbound Lab. Sie entsteht aus einer festen Liste erlaubter Angaben (`TEAMS_ALLOWED`):

- keine IBAN, kein Mailtext, keine ausgelesenen Felder, kein Absender, keine Zusammenfassung
- aus dem Betreff werden E-Mail-Adressen und alles, was wie eine IBAN aussieht, entfernt; der Betreff lässt
  sich ganz abschalten
- keine Knöpfe außer dem Link: freigegeben wird nur in Inbound Lab

## n8n und Make

Beide Vorlagen sind signierte Webhooks (Aufbau und Signatur wie in [webhook.md](webhook.md)). Das Payload
ist versioniert:

```json
{
  "schema_version": 1,
  "id": "ilab-3-1287-5",
  "event": "case.created",
  "created_at": "2026-12-23T10:12:03+00:00",
  "job": {
    "id": 1287,
    "url": "https://inbound.example/app/inbox/1287",
    "category": "invoice",
    "priority": "medium"
  },
  "data": {
    "lieferant": "Stadtwerke Nord GmbH",
    "rechnungsnummer": "2026-12-0942",
    "betrag": 1317.2
  }
}
```

`data` ist das Ergebnis des Mappings im Use-Case. Header: `X-Inbound-Timestamp` (Unix-Zeit),
`X-Inbound-Signature` (`sha256=` + HMAC-SHA256 über `"{timestamp}.{roher Body}"` mit dem Signing-Secret)
und `Idempotency-Key` (gleich `id`, auch bei Wiederholungen).

**Prüfen Sie die Signatur, bevor der Workflow irgendetwas tut**, und verwerfen Sie Zeitstempel, die älter
als 5 Minuten sind. Antwortet der Workflow nicht mit `2xx`, wiederholt Inbound Lab die Zustellung; nutzen Sie
`id`, um Duplikate zu erkennen.

### Signatur in n8n prüfen

1. **Webhook**-Knoten: Methode `POST`, unter *Options* **Raw Body** einschalten. In Inbound Lab die
   Production-URL eintragen (die Test-URL gilt nur, solange der Editor lauscht).
2. **Code**-Knoten direkt dahinter (JavaScript, „Run Once for All Items“). Das Secret gehört in eine
   Umgebungsvariable oder ein Credential, nicht in den Code. Für `crypto` muss n8n mit
   `NODE_FUNCTION_ALLOW_BUILTIN=crypto` laufen.

   ```js
   const crypto = require("crypto");
   const item = $input.first();
   const headers = item.json.headers;
   const timestamp = headers["x-inbound-timestamp"];
   const signature = headers["x-inbound-signature"] || "";
   const raw = await this.helpers.getBinaryDataBuffer(0, "data");  // roher Body (Option Raw Body)
   const expected = "sha256=" + crypto.createHmac("sha256", $env.INBOUND_SIGNING_SECRET)
     .update(`${timestamp}.`).update(raw).digest("hex");
   const fresh = Math.abs(Date.now() / 1000 - Number(timestamp)) <= 300;
   const valid = fresh && expected.length === signature.length
     && crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(signature));
   if (!valid) throw new Error("Signatur ungültig");
   const body = JSON.parse(raw.toString("utf8"));
   if (body.schema_version !== 1) throw new Error("Unbekannte schema_version");
   return [{ json: body }];
   ```

3. Danach mit `{{$json.data}}` und `{{$json.job.url}}` weiterarbeiten. Je nach n8n-Version heißt die
   Binäreigenschaft des rohen Bodys anders als `data`; sie steht in der Ausgabe des Webhook-Knotens.

### Signatur in Make prüfen

1. Modul **Webhooks > Custom webhook** anlegen. In den erweiterten Einstellungen **Get request headers** und
   **JSON pass-through** einschalten, damit der Body unverändert als Text ankommt. Die Adresse in Inbound Lab
   eintragen.
2. Direkt dahinter einen **Filter** mit zwei Bedingungen (Text, „Equal to“ bzw. Zahl, „Less than“):

   ```
   "sha256=" + sha256(<Header x-inbound-timestamp> + "." + <Body-Text>; "hex"; <Signing-Secret>)
       gleich <Header x-inbound-signature>
   abs(formatDate(now; "X") - <Header x-inbound-timestamp>)  kleiner als 300
   ```

   `sha256(Text; Kodierung; Schlüssel)` rechnet mit Schlüssel einen HMAC. Einen Header liest
   `first(map(headers; "value"; "name"; "x-inbound-timestamp"))`, den Body-Text das Feld `value` des
   Webhook-Moduls. Das Secret am besten als Szenario-Variable ablegen.
3. Danach den Body mit **JSON > Parse JSON** lesen und `schema_version` prüfen. Bezeichnungen der Module
   können je nach Make-Version leicht abweichen.

## Lexware Office und sevDesk

Beide Vorlagen legen aus einer Eingangsrechnung **nur einen Belegentwurf** an. Gebucht, bezahlt oder
freigegeben wird im Buchhaltungssystem von Menschen.

| | Lexware Office | sevDesk |
|---|---|---|
| Anfrage | `POST https://api.lexware.io/v1/vouchers` | `POST https://my.sevdesk.de/api/v1/Voucher/Factory/saveVoucher` |
| Anmeldung | `Authorization: Bearer …` (Public API) | `Authorization: <API-Token>` |
| Status | `voucherStatus: unchecked` („zu prüfen“) | `status: 50` (Entwurf) |
| Kontakt | Sammelkontakt (`useCollectiveContact`) | nur `supplierName` als Text |
| Verbindungstest | `GET /v1/profile` | `GET /api/v1/Tools/bookkeepingSystemVersion` |
| Referenz | Beleg-ID (`id`) | `objects.voucher.id` |

Übertragen werden Lieferant (als Text), Rechnungsnummer, Rechnungs- und Fälligkeitsdatum, Bruttobetrag, Steuer
zum eingestellten Satz und ein Link zum Vorgang. Welche Felder des Use-Cases das sind, steht in der Vorlage
(Standard: `lieferant`, `rechnungsnummer`, `betrag`, `rechnungsdatum`, `faellig_am`). Ohne gültigen Betrag wird
nichts übergeben. Fehlt das Rechnungsdatum, gilt das heutige Datum mit einem Hinweis im Beleg.

Feste Regeln, unabhängig von Use-Case und Mandant:

- **Keine IBAN.** Die Vorlagen übertragen kein Bankfeld; aus allen Texten des Belegs wird entfernt, was wie
  eine IBAN aussieht. Es entsteht kein Kontakt, also werden auch keine Stammdaten geändert.
- **Vier Augen bei Hochrisiko.** Hat ein Vorgang ein Hochrisiko-Merkmal (Bankverbindung, Zahlung, Löschung),
  verlangt die Freigabe zwei verschiedene Personen, auch wenn der Use-Case das Vier-Augen-Prinzip ausschaltet
  und auch in Sandbox-Mandanten. Fehlt die zweite Freigabe trotzdem (z. B. bei einer Zustellung über einen
  anderen Weg), wird die Zustellung nicht gesendet und als fehlgeschlagen markiert.
- **Nie buchen, nie zahlen.** Kein Endpunkt zum Buchen, Festschreiben oder Bezahlen wird aufgerufen.

In sevDesk verlangt die neuere Buchhaltungsversion ein Buchungskonto (`accountDatev`) und eine Steuerregel
(`taxRule`); beide IDs lassen sich in der Vorlage eintragen. In Lexware Office ordnen Sie den Beleg ohne
eingetragene Buchungskategorie selbst zu.

## Jira Cloud

| | |
|---|---|
| Anfrage | `POST {Adresse}/rest/api/3/issue` |
| Anmeldung | Basic mit E-Mail des Kontos und API-Token (id.atlassian.com > Sicherheit) |
| Verbindungstest | `GET {Adresse}/rest/api/3/myself` |
| Referenz | Issue-Schlüssel (`key`, z. B. `SUP-42`) |

Projekt und Vorgangstyp sind einstellbar. Zusammenfassung ist der Betreff; die Beschreibung ist im Atlassian
Document Format (ADF): Zusammenfassung als Absatz, ausgelesene Felder als Liste, Link zum Vorgang. Labels:
Kategorie, `prio-<priorität>` und die weiteren Labels (Leerzeichen werden zu Bindestrichen). Die Priorität
setzt die Vorlage nur, wenn eingeschaltet (niedrig → Low, normal → Medium, hoch → High, dringend → Highest),
weil viele Projekte das Feld beim Anlegen nicht erlauben. Am besten ein eigenes Jira-Konto nur für Inbound Lab
mit Rechten im Zielprojekt verwenden.
