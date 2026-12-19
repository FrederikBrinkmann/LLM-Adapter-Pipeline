# Produktseite Inbound Lab

Statische Produkt- und Demoseite für die Pipeline aus dieser Arbeit: eingehende E-Mails werden klassifiziert und als fertiger Vorgang im Ticketsystem, CRM, ERP oder Bestandssystem angelegt.

- Eine einzige Datei: `index.html` (HTML, CSS und JavaScript inline, Schrift Archivo über Google Fonts)
- Lokal ansehen: Datei im Browser öffnen oder `python3 -m http.server` in diesem Ordner starten
- Hosting: GitHub Pages über den Workflow `.github/workflows/pages.yml`. Er veröffentlicht den Ordner `website/` bei jedem Push auf `main`, der diesen Ordner ändert. Einmalig nötig: unter Settings → Pages bei „Source“ die Option „GitHub Actions“ wählen.

Vor dem Livegang ersetzen: `example.com` (Canonical, Open Graph), `kontakt@example.com`, Impressum- und Datenschutz-Links, Open-Graph-Bild sowie die Beispielwerte (5 Min. pro Mail, < 10 s). Aussagen zu DSGVO, AV-Vertrag und On-Premises vor Veröffentlichung rechtlich prüfen lassen.
