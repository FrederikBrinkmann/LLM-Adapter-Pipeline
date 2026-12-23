# Webhook: Vorgänge im eigenen System empfangen

Mit einem Zielsystem vom Typ **Webhook** schickt Inbound Lab jeden fertigen Vorgang als HTTP-POST an eine
URL Ihres Systems. Das Payload bestimmt das Mapping des Use-Cases.

## Anfrage

```
POST https://ihr-system.example/inbound
Content-Type: application/json
Idempotency-Key: ilab-3-1287-5
X-Inbound-Timestamp: 1797710000
X-Inbound-Signature: sha256=5d0c…
```

```json
{
  "schema_version": 1,
  "id": "ilab-3-1287-5",
  "event": "case.created",
  "created_at": "2026-12-19T10:12:03+00:00",
  "job": {
    "id": 1287,
    "url": "https://inbound.example/app/inbox/1287",
    "category": "invoice",
    "priority": "medium"
  },
  "data": { "…": "Ergebnis des Mappings" }
}
```

- `schema_version` nennt den Aufbau des Umschlags. Neue Felder können ohne neue Version hinzukommen;
  wird ein Feld umbenannt, entfernt oder anders belegt, steigt die Version. Prüfen Sie die Version und
  ignorieren Sie unbekannte Felder.
- `job` enthält nur Nummer, Link, Kategorie und Priorität des Vorgangs, keine Inhalte. Inhalte stehen in
  `data` und bestimmt allein das Mapping des Use-Cases.
- `id` und der Header `Idempotency-Key` sind für einen Vorgang und ein Zielsystem immer gleich, auch bei Wiederholungen. Speichern Sie die ID und ignorieren Sie Duplikate.
- `event` ist im Konnektor einstellbar, Standard ist `case.created`. Der Verbindungstest sendet ein Probe-Payload
  mit `"test": true` in `data`.
- Vorlagen für n8n und Make und wie Sie dort die Signatur prüfen: [zielsysteme.md](zielsysteme.md#n8n-und-make).

## Antwort

| Ihre Antwort | Verhalten |
|---|---|
| `200`, `201`, `202`, `204` | zugestellt |
| `408`, `425`, `429`, `5xx`, Zeitüberschreitung, Netzwerkfehler | Wiederholung mit wachsendem Abstand, bis zu 6 Versuche; `Retry-After` (Sekunden oder Datum, höchstens 1 Stunde) wird beachtet |
| andere `4xx` | endgültig fehlgeschlagen, sichtbar im „Posteingang“ und von Hand wiederholbar |

Gibt Ihr System eine Vorgangsnummer zurück (`id`, `ticket_id`, `reference`, `key` oder `number` im JSON), erscheint sie beim
Vorgang als externe Referenz.

## Signatur prüfen

Ist im Konnektor ein Signing-Secret hinterlegt, enthält jede Anfrage:

- `X-Inbound-Timestamp`: Unix-Zeit in Sekunden
- `X-Inbound-Signature`: `sha256=` + HMAC-SHA256 mit dem Secret über `"{timestamp}.{roher Body}"`, hexadezimal

Prüfen Sie die Signatur über den **rohen** Body, bevor Sie ihn als JSON parsen. Lehnen Sie alte
Zeitstempel ab, etwa älter als 5 Minuten. Das verhindert, dass jemand eine abgefangene Anfrage erneut
abspielt.

### Python

```python
import hashlib, hmac, time

def verify(secret: str, timestamp: str, body: bytes, signature: str, tolerance: int = 300) -> bool:
    if abs(time.time() - int(timestamp)) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={expected}", signature)
```

### Node.js

```js
import crypto from "node:crypto";

export function verify(secret, timestamp, rawBody, signature, tolerance = 300) {
  if (Math.abs(Date.now() / 1000 - Number(timestamp)) > tolerance) return false;
  const expected = "sha256=" + crypto.createHmac("sha256", secret).update(`${timestamp}.`).update(rawBody).digest("hex");
  return expected.length === signature.length && crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(signature));
}
```

## Alternative: REST-API des Kunden direkt

Hat Ihr System schon eine API zum Anlegen von Vorgängen, ist oft kein Webhook-Empfänger nötig. Ein
Zielsystem vom Typ **REST-API** ruft Ihre API direkt auf. Möglich sind:
- Bearer-Token, Basic, API-Key-Header oder OAuth2 Client Credentials
- eigene Header und Erfolgscodes
- `reference_path` für die Vorgangsnummer in der Antwort, z. B. `data.id`

Das Mapping des Use-Cases formt das Payload genau so, wie Ihre API es erwartet.
